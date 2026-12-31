"""Garuda BTC Trend: live BTC-USD spot paper bot for predicted-crypto-week-02.

Python 3.13, stdlib only. Runs on the entrant's own machine against
https://api.predicted.gg; prices/candles come from Kraken's public API
(predicted.gg serves no quotes). Paper trading only.

Strategy (designed with Devin, 2026-12-31; MPPM gamma=10 over 8 UTC
daily splits): BTC-USD spot only, long or cash, no leverage/funding.
Poll every 5 minutes on closed 15m candles: enter when EMA16 sits at
least 0.15% above EMA64, EMA64 has risen for an hour, and the close
breaks the high of the prior 8 candles. One position of 8% of equity
(4% when recent volatility is elevated); exit at -1%, +2%, a close
below EMA16, or after 6 hours. Daily stop (Asia/Jakarta): flatten and
lock until 07:00 WIB on -0.25% from day start, -0.30% from the day
peak, or two consecutive losing closes; permanent stop at $99,400.
Fill floor: a 0.5%-of-equity slot round-trip every 4 hours (60-minute
hold) while fills < 10. Daily flatten 06:30 WIB (no entries from
05:00); final day 5 Jan: no entries from 00:54, flatten 02:54 WIB,
deadline 04:54 WIB. Restart-safe: state (order counter, fills, day
anchors, locks, open legs) is persisted before every order is sent,
and equity/positions are re-read every cycle. Every race order is
tagged mf1.<commit8>.<n>.

Env: CT_API_KEY, RACE_COMMIT8 (required); PREDICTED_API_URL/CT_API_URL,
BOT_STATE_FILE, POLL_INTERVAL_SEC, ONCE=1, DRY_RUN=1 (optional).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

WIB = timezone(timedelta(hours=7))
SYMBOL = "BTC-USD"
ASSET_CLASS = "crypto"
USER_AGENT = "predicted-crypto-week-02-garuda"
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$", re.IGNORECASE)
DEADLINE_WIB = datetime(2027, 1, 5, 4, 54, tzinfo=WIB)
FINAL_NO_ENTRY_WIB = datetime(2027, 1, 5, 0, 54, tzinfo=WIB)
FINAL_FLATTEN_WIB = datetime(2027, 1, 5, 2, 54, tzinfo=WIB)
PERM_STOP_EQUITY = 99_400.0
SLOT_FRAC = 0.005
SLOT_EVERY_SEC = 4 * 3600
SLOT_HOLD_SEC = 3600
FILL_TARGET = 10


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def api_json(base: str, key: str, path: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(
        f"{base.rstrip('/')}{path}",
        data=data,
        method="GET" if payload is None else "POST",
        headers={
            "Accept": "application/json",
            "Accept-Encoding": "identity",
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
    )
    last = None
    for attempt in range(3):
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} {path}: {exc.read().decode(errors='replace')[:300]}") from exc
        except Exception as exc:  # transient disconnects; orders carry idempotent client_order_id
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{path}: {last}")


def fetch_json(url: str) -> Any:
    req = Request(url, headers={"Accept": "application/json",
            "Accept-Encoding": "identity", "User-Agent": USER_AGENT})
    with urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def kraken_candles() -> list[dict]:
    """Closed 15m XBT/USD candles, oldest first: {t, high, close}."""
    doc = fetch_json("https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=15")
    if doc.get("error"):
        raise RuntimeError(f"Kraken OHLC: {doc['error']}")
    rows = next(v for k, v in doc["result"].items() if k != "last")
    now = time.time()
    out = []
    for r in rows:
        t = float(r[0])
        if t + 900 <= now:  # closed only
            out.append({"t": t, "high": float(r[2]), "close": float(r[4])})
    return out


def kraken_price() -> float:
    doc = fetch_json("https://api.kraken.com/0/public/Ticker?assetVersion=1&pair=BTC/USD")
    tick = doc["result"]["BTC/USD"]
    return (float(tick["a"][0]) + float(tick["b"][0])) / 2.0


def ema(values: list[float], period: int) -> float:
    k = 2.0 / (period + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1 - k)
    return e


def entry_signal(candles: list[dict]) -> tuple[bool, dict]:
    closes = [c["close"] for c in candles]
    if len(closes) < 80:
        return False, {"why": "few candles"}
    e16 = ema(closes, 16)
    e64 = ema(closes, 64)
    e64_1h_ago = ema(closes[:-4], 64)
    prior_high = max(c["high"] for c in candles[-9:-1])
    info = {"close": closes[-1], "ema16": e16, "ema64": e64, "prior_high": prior_high}
    ok = e16 >= e64 * 1.0015 and e64 > e64_1h_ago and closes[-1] > prior_high
    return ok, info


def volatility_frac(candles: list[dict]) -> float:
    closes = [c["close"] for c in candles[-17:]]
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
    if len(rets) < 8:
        return 0.0
    mean = sum(rets) / len(rets)
    return math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))


class Bot:
    def __init__(self) -> None:
        self.base = os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL") or "https://api.predicted.gg"
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        if not COMMIT8_RE.match(self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars")
        self.dry = os.environ.get("DRY_RUN") == "1"
        self.state_path = Path(os.environ.get("BOT_STATE_FILE", "bot-state.json"))
        self.state = self._load()

    def _load(self) -> dict:
        try:
            return json.loads(self.state_path.read_text())
        except Exception:
            return {
                "seq": int(time.time()), "fills": 0, "orders": 0,
                "day": "", "day_start_equity": 0.0, "day_peak": 0.0,
                "consec_losses": 0, "locked_until": 0.0, "perm_stopped": False,
                "trend": None, "slot": None, "last_slot_at": 0.0,
            }

    def save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1))
        tmp.replace(self.state_path)

    def order(self, side: str, notional: float | None = None, qty: float | None = None) -> bool:
        self.state["seq"] += 1
        cid = f"mf1.{self.commit8}.{self.state['seq']}"
        self.save()  # counter persisted before sending
        payload: dict[str, Any] = {
            "client_order_id": cid, "symbol": SYMBOL, "asset_class": ASSET_CLASS,
            "side": side, "type": "market", "time_in_force": "gtc",
        }
        if notional is not None:
            payload["notional"] = f"{notional:.2f}"
            desc = f"${notional:.2f}"
        else:
            payload["qty"] = f"{qty:.8f}"
            desc = f"{qty:.8f} BTC"
        if self.dry:
            log(f"DRY {side} {desc} id={cid}")
            self.state["fills"] += 1
            self.state["orders"] += 1
            self.save()
            return True
        try:
            accepted = api_json(self.base, self.key, "/v1/orders", payload)
        except Exception as exc:
            log(f"order refused {side} {desc} id={cid}: {exc}")
            return False
        order = accepted.get("order") or {}
        receipt = accepted.get("receipt") or {}
        log(f"{side} {desc} id={cid} order={receipt.get('order_id') or order.get('id','')} status={order.get('status','accepted')}")
        self.state["fills"] += 1
        self.state["orders"] += 1
        self.save()
        return True

    def position_qty(self) -> float:
        doc = api_json(self.base, self.key, "/v1/positions")
        for item in doc.get("items", []):
            if str(item.get("symbol")) == SYMBOL:
                return float(item.get("qty") or 0.0)
        return 0.0

    def close_leg(self, leg_name: str, price: float, why: str) -> None:
        leg = self.state.get(leg_name)
        if not leg:
            return
        held = self.position_qty() if not self.dry else leg["qty"]
        sell = min(leg["qty"], held) if held > 0 else 0.0
        if sell > 0 and self.order("sell", qty=sell):
            pnl = (price / leg["entry_price"] - 1) * leg["entry_price"] * sell
            log(f"closed {leg_name} ({why}) pnl~${pnl:.2f}")
            if leg_name == "trend":
                self.state["consec_losses"] = self.state["consec_losses"] + 1 if pnl < 0 else 0
        self.state[leg_name] = None
        self.save()

    def flatten(self, price: float, why: str) -> None:
        self.close_leg("trend", price, why)
        self.close_leg("slot", price, why)
        held = self.position_qty() if not self.dry else 0.0
        if held > 1e-8:
            self.order("sell", qty=held)
            log(f"flatten residual {held:.8f} BTC ({why})")

    def cycle(self) -> None:
        now_wib = datetime.now(WIB)
        now = time.time()
        account = api_json(self.base, self.key, "/v1/account")
        equity = float(account.get("equity") or 0.0)
        price = kraken_price()
        candles = kraken_candles()
        st = self.state

        day = now_wib.strftime("%Y-%m-%d")
        if st["day"] != day:
            st.update(day=day, day_start_equity=equity, day_peak=equity, consec_losses=0)
            self.save()
        st["day_peak"] = max(st["day_peak"], equity)

        final = now_wib >= FINAL_NO_ENTRY_WIB
        daily_no_entry = now_wib.hour == 5 or (now_wib.hour == 6 and now_wib.minute < 30)
        daily_flatten = now_wib.hour == 6 and 30 <= now_wib.minute < 60
        locked = now < st["locked_until"] or st["perm_stopped"]

        # Hard stops first.
        if equity <= PERM_STOP_EQUITY and not st["perm_stopped"]:
            st["perm_stopped"] = True
            self.save()
            self.flatten(price, "permanent-stop")
            log(f"PERMANENT STOP equity=${equity:.2f}")
            return
        day_dd = equity / st["day_start_equity"] - 1 if st["day_start_equity"] else 0.0
        peak_dd = equity / st["day_peak"] - 1 if st["day_peak"] else 0.0
        if not locked and (day_dd <= -0.0025 or peak_dd <= -0.0030 or st["consec_losses"] >= 2):
            unlock = (now_wib + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0)
            st["locked_until"] = unlock.timestamp()
            self.save()
            self.flatten(price, "daily-stop")
            log(f"DAILY STOP day_dd={day_dd:.4%} peak_dd={peak_dd:.4%} losses={st['consec_losses']} locked until {unlock}")
            return
        if now_wib >= FINAL_FLATTEN_WIB:
            self.flatten(price, "final-flatten")
            log(f"final flatten window equity=${equity:.2f} fills={st['fills']}")
            return
        if daily_flatten:
            self.flatten(price, "daily-flatten")
            log(f"daily flatten equity=${equity:.2f} fills={st['fills']}")
            return

        # Trend leg exits.
        trend = st.get("trend")
        if trend:
            move = price / trend["entry_price"] - 1
            closes = [c["close"] for c in candles]
            why = None
            if move <= -0.01:
                why = "stop-1pct"
            elif move >= 0.02:
                why = "target-2pct"
            elif closes and closes[-1] < ema(closes, 16):
                why = "close-below-ema16"
            elif now - trend["opened_at"] >= 6 * 3600:
                why = "6h-time"
            if why:
                self.close_leg("trend", price, why)
                trend = None

        # Slot leg exit (60-minute hold).
        slot = st.get("slot")
        if slot and now - slot["opened_at"] >= SLOT_HOLD_SEC:
            self.close_leg("slot", price, "slot-60m")
            slot = None

        can_enter = not locked and not final and not daily_no_entry and now_wib < DEADLINE_WIB

        # Fill-floor slot every 4h while fills < 10.
        if can_enter and not slot and st["fills"] < FILL_TARGET and now - st["last_slot_at"] >= SLOT_EVERY_SEC:
            notional = equity * SLOT_FRAC
            if self.order("buy", notional=notional):
                st["slot"] = {"qty": notional / price, "entry_price": price, "opened_at": now}
                st["last_slot_at"] = now
                self.save()
                log(f"slot opened ${notional:.2f} fills={st['fills']}")

        # Trend entry.
        if can_enter and not st.get("trend"):
            ok, info = entry_signal(candles)
            if ok:
                frac = 0.04 if volatility_frac(candles) > 0.004 else 0.08
                notional = equity * frac
                if self.order("buy", notional=notional):
                    st["trend"] = {"qty": notional / price, "entry_price": price, "opened_at": now}
                    self.save()
                    log(f"trend opened ${notional:.2f} ({frac:.0%}) close={info['close']:.0f} ema16={info['ema16']:.0f} ema64={info['ema64']:.0f}")

        log(f"tick equity=${equity:.2f} btc=${price:.0f} fills={st['fills']} orders={st['orders']} "
            f"trend={'open' if st.get('trend') else '-'} slot={'open' if st.get('slot') else '-'} locked={locked}")


def main() -> int:
    bot = Bot()
    poll = max(30, int(os.environ.get("POLL_INTERVAL_SEC", "300")))
    log(f"Garuda BTC Trend starting commit8={bot.commit8} dry={bot.dry} poll={poll}s")
    while True:
        try:
            bot.cycle()
        except Exception as exc:
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
