#!/usr/bin/env python3
"""Replay a historical trading day candle-by-candle through LiveEngine."""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.data.calendar import interval_minutes
from app.data.store import CandleStore
from app.db import init_db
from app.engine.live import LiveEngine
from app.settings import get_settings


def main() -> None:
    ap = argparse.ArgumentParser(description="Replay a historical day through LiveEngine.")
    ap.add_argument("--symbol", default="NIFTY")
    ap.add_argument("--timeframe", default="5m", choices=["5m", "15m"])
    ap.add_argument("--date", required=True, help="Date YYYY-MM-DD to replay")
    ap.add_argument("--delay", type=float, default=0.0, help="Seconds to pause between candles")
    args = ap.parse_args()

    cfg = get_settings()
    init_db()
    store = CandleStore(settings=cfg)
    target_date = datetime.fromisoformat(args.date).date()
    day_start = datetime.combine(target_date, datetime.min.time())
    day_end = datetime.combine(target_date, datetime.max.time())

    day_df = store.get_candles(args.symbol.upper(), args.timeframe, start=day_start, end=day_end)
    if day_df.empty:
        sys.exit(f"No {args.timeframe} candles found for {args.symbol} on {args.date}.")

    def on_ev(ev: dict) -> None:
        print(f"  [EVENT] {ev}")

    engine = LiveEngine(settings=cfg, on_event=on_ev)
    bar_min = interval_minutes(args.timeframe)

    print(f"Replaying {len(day_df)} candles for {args.symbol} ({args.timeframe}) on {args.date}...")
    for row in day_df.itertuples(index=False):
        close_ts = pd.Timestamp(row.datetime).to_pydatetime() + timedelta(minutes=bar_min)
        cards = engine.process_candle_close(args.symbol.upper(), args.timeframe, close_ts)
        for c in cards:
            print(
                f"  [CARD {close_ts.strftime('%H:%M')}] {c['symbol']} {c['side']} "
                f"({c['strategy']}) score={c['score']} entry={c['entry_trigger']} "
                f"SL={c['stop']} TP={c['target']} hidden={c['hidden_reason']}"
            )
        if args.delay > 0:
            time.sleep(args.delay)

    print("Replay complete.")


if __name__ == "__main__":
    main()
