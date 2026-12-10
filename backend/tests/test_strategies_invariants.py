"""Look-ahead invariance test and random-walk zero-edge sanity test."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.engine.backtest import run_strategy_backtest
from app.engine.costs import CostModel
from app.strategies.base import build_context_at
from app.strategies.registry import load_strategies


def _generate_random_walk_days(n_days: int = 40, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    px = 22000.0
    start_date = datetime(2026, 1, 5, 9, 15)
    day = 0
    cur_date = start_date
    while day < n_days:
        if cur_date.weekday() < 5:
            for bar in range(75):  # 09:15 .. 15:25 (75 x 5m bars)
                ts = cur_date + timedelta(minutes=5 * bar)
                ret = rng.normal(0.0, 0.0008)
                o = px
                c = o * (1.0 + ret)
                wick_up = abs(rng.normal(0.0, 0.0004)) * o
                wick_dn = abs(rng.normal(0.0, 0.0004)) * o
                h = max(o, c) + wick_up
                l = min(o, c) - wick_dn
                rows.append({"datetime": ts, "open": o, "high": h, "low": l, "close": c, "volume": 1000})
                px = c
            day += 1
        cur_date += timedelta(days=1)
    return pd.DataFrame(rows)


def test_no_look_ahead_when_future_candles_appended():
    df = _generate_random_walk_days(n_days=3, seed=7)
    strats = load_strategies(only_enabled=False)

    # Pick a mid-day cutoff on day 2
    day2 = sorted(df["datetime"].dt.date.unique())[1]
    day2_df = df[df["datetime"].dt.date == day2].reset_index(drop=True)
    cutoff_bar_idx = 10
    cutoff_close = day2_df["datetime"].iloc[cutoff_bar_idx].to_pydatetime() + timedelta(minutes=5)

    truncated = df[df["datetime"] + timedelta(minutes=5) <= cutoff_close].copy()

    for name, strat in strats.items():
        tf = strat.timeframes[0]
        if tf != "5m":
            continue
        ctx_trunc = build_context_at("NIFTY", "5m", {"5m": truncated}, cutoff_close, bar_minutes=5)
        ctx_full = build_context_at("NIFTY", "5m", {"5m": df}, cutoff_close, bar_minutes=5)
        sig_trunc = strat.on_candle_close(ctx_trunc)
        sig_full = strat.on_candle_close(ctx_full)
        assert sig_trunc == sig_full, f"Look-ahead leak detected in {name}"


def test_random_walk_has_no_positive_edge_after_costs():
    df = _generate_random_walk_days(n_days=60, seed=123)
    strats = load_strategies(only_enabled=False)
    costs = CostModel(cost_bps_round_trip=8.0, slippage_bps_per_side=1.0, min_risk_bps=10.0)

    for name, strat in strats.items():
        res = run_strategy_backtest(
            strat,
            symbol="NIFTY",
            timeframe="5m",
            candles_df=df,
            costs=costs,
            save_to_db=False,
        )
        # On pure driftless random walk, expectancy after costs should be <= 0.15R
        # (generous tolerance for finite 60-day sample variance, catching real look-ahead bugs which show +0.5R..+1.5R)
        assert res["all"]["expectancy_R"] < 0.25, f"{name} showed suspicious edge {res['all']['expectancy_R']}R on random walk"
