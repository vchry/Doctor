#!/usr/bin/env python3
"""Backfill historical candles into SQLite from Angel One, Yahoo, or CSV."""
from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.data.angel_one import AngelOneProvider
from app.data.base import resample_5m_to_15m
from app.data.calendar import now_ist
from app.data.csv_provider import CsvProvider
from app.data.store import CandleStore
from app.data.yahoo import YahooProvider
from app.db import init_db
from app.settings import get_settings


def main() -> None:
    ap = argparse.ArgumentParser(description="Backfill historical candles into SetupScout SQLite.")
    ap.add_argument("--symbol", default="NIFTY", help="NIFTY, BANKNIFTY, or ALL")
    ap.add_argument("--days", type=int, default=60, help="Number of calendar days to backfill")
    ap.add_argument("--source", choices=["angel", "yahoo", "csv"], default="yahoo")
    ap.add_argument("--csv-path", default=None, help="Optional CSV file path when --source csv")
    args = ap.parse_args()

    cfg = get_settings()
    init_db()
    store = CandleStore(settings=cfg)
    symbols = cfg.data.symbols if args.symbol.upper() == "ALL" else [args.symbol.upper()]

    end = now_ist()
    start = end - timedelta(days=args.days)

    for sym in symbols:
        if args.source == "angel":
            provider = AngelOneProvider(cfg)
            provider.login()
            df_5m = provider.get_candles(sym, "5m", start, end)
        elif args.source == "csv":
            path_map = {(sym, "5m"): args.csv_path} if args.csv_path else None
            provider = CsvProvider(path_map=path_map)
            df_5m = provider.get_candles(sym, "5m", start, end)
        else:
            provider = YahooProvider()
            df_5m = provider.get_candles(sym, "5m", start, end)

        if df_5m.empty:
            print(f"[{sym}] No 5m candles returned from {args.source}.")
            continue

        n5 = store.upsert_candles(sym, "5m", df_5m)
        df_15m = resample_5m_to_15m(df_5m)
        n15 = store.upsert_candles(sym, "15m", df_15m) if not df_15m.empty else 0
        partial = store.detect_partial_days(sym, "5m", start.date(), end.date())
        print(
            f"[{sym}] Stored {n5} 5m candles and {n15} 15m candles "
            f"({df_5m['datetime'].iloc[0]} -> {df_5m['datetime'].iloc[-1]}), "
            f"5m partial days: {len(partial)}"
        )


if __name__ == "__main__":
    main()
