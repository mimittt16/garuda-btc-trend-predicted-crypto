# Garuda BTC Trend — predicted-crypto-week-02

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/mimittt16/garuda-btc-trend-predicted-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/mimittt16/garuda-btc-trend-predicted-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Live BTC-USD spot paper-trading bot for the make.fun
`predicted-crypto-week-02` bounty on predicted.gg. Paper trading only;
not financial advice.

## Strategy

Designed with Devin (2026-12-31) for annualized MPPM (gamma=10) over
the race window's UTC daily splits, where variance is heavily taxed:

- **Instrument:** BTC-USD spot only, long or cash — no leverage, no
  funding, no liquidation risk while the host is down.
- **Entry:** poll every 5 minutes on closed 15m Kraken candles; enter
  when EMA16 is at least 0.15% above EMA64, EMA64 has risen for an
  hour, and the close breaks the high of the prior 8 candles.
- **Sizing/exit:** one position of 8% of equity (4% when recent
  volatility is elevated); exit at -1%, +2%, a close below EMA16, or
  after 6 hours.
- **Daily stop (Asia/Jakarta):** flatten and lock until 07:00 WIB on
  -0.25% from day start, -0.30% from the day peak, or two consecutive
  losing closes; permanent stop at $99,400 equity.
- **Fill floor:** a 0.5%-of-equity slot round-trip every 4 hours
  (60-minute hold) while fills < 10.
- **Flatten:** daily no entries from 05:00, flatten 06:30 WIB; final
  day 5 Jan 2027 no entries from 00:54, flatten 02:54 WIB, deadline
  04:54 WIB.
- **Restart-safe:** order counter, fills, day anchors, locks and open
  legs persist in a state file (counter saved before every order);
  equity/positions are re-read from predicted.gg every cycle. Every
  race order is tagged `mf1.<commit8>.<n>`.

Parameters were not backtested before the race; small slot round-trips
can drag MPPM negative if the trend leg does not earn.

## Run

```sh
cd python
CT_API_KEY=<agent key> RACE_COMMIT8=<commit8> python3 main.py
```

Optional env: `PREDICTED_API_URL`/`CT_API_URL`, `BOT_STATE_FILE`,
`POLL_INTERVAL_SEC` (default 300), `ONCE=1`, `DRY_RUN=1`.
`python/bind.py` writes the bind-by-receipt `PREDICTED.json`.
The sandbox entrypoint `main.py` at the repo root only copies
`PREDICTED.json` to `/output/PREDICTED.json`. No secrets in this repo.

MIT license.
