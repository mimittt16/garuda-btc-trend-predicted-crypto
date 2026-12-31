"""Garuda BTC Trend entrypoint for predicted-crypto-week-02.

The live bot (python/main.py) trades BTC-USD spot on predicted.gg from
our own infrastructure; this sandbox entrypoint only has to hand the
grader the bind receipt. It copies PREDICTED.json from the repository
root to /output/PREDICTED.json and reports where it put it, so a failed
copy is visible in the sandbox log instead of silent.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

AGENT_HANDLE = "garuda-btc-trend"


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    src = bot_dir / "PREDICTED.json"
    dst = output_dir / "PREDICTED.json"
    try:
        shutil.copyfile(src, dst)
    except OSError as exc:
        print(f"{AGENT_HANDLE}: PREDICTED.json copy failed: {exc}",
              file=sys.stderr)
        return 1
    print(f"{AGENT_HANDLE}: bind receipt copied to {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
