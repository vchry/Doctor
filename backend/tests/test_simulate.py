"""Unit tests for simulate_signal(), metrics(), scorecard, daily rules, and exclusions."""
from __future__ import annotations

from datetime import datetime, time, timedelta

import pandas as pd

from app.engine.backtest import apply_fixed_daily_rules, run_strategy_backtest
from app.engine.costs import CostModel
from app.engine.metrics import compute_metrics, evaluate_scorecard
from app.engine.simulate import SimulatedTrade, simulate_signal
from app.strategies.base import Signal, TrailRule
from app.strategies.orb import ORBStrategy


def _make_signal(side: str = "LONG", entry: float = 1000.0, stop: float = 990.0, trail: TrailRule | None = None) -> Signal:
    t0 = datetime(2026, 6, 1, 9, 30)
    return Signal(
        strategy="test",
        symbol="NIFTY",
        timeframe="5m",
        side=side,  # type: ignore[arg-type]
        signal_time=t0,
        entry_trigger=entry,
        entry_mode="NEXT_OPEN",
        stop=stop,
        rr_target=2.0,
        trail=trail,
        valid_until=t0 + timedelta(minutes=30),
        max_slippage_pts=50.0,
        notes="test",
    )


def test_stop_wins_ties_on_same_candle():
    sig = _make_signal("LONG", entry=1000.0, stop=990.0)
    df = pd.DataFrame(
        [
            {"datetime": datetime(2026, 6, 1, 9, 30), "open": 1000.0, "high": 1025.0, "low": 985.0, "close": 1020.0},
        ]
    )
    costs = CostModel(cost_bps_round_trip=8.0, slippage_bps_per_side=1.0, min_risk_bps=10.0)
    tr = simulate_signal(sig, df, costs)
    assert tr is not None
    assert tr.reason == "SL"
    assert tr.r_mult < 0
    assert tr.cost_r > 0


def test_gap_through_stop_fills_at_open():
    sig = _make_signal("LONG", entry=1000.0, stop=990.0)
    df = pd.DataFrame(
        [
            {"datetime": datetime(2026, 6, 1, 9, 30), "open": 1000.0, "high": 1005.0, "low": 995.0, "close": 1002.0},
            {"datetime": datetime(2026, 6, 1, 9, 35), "open": 980.0, "high": 985.0, "low": 978.0, "close": 982.0},
        ]
    )
    costs = CostModel(cost_bps_round_trip=0.0, slippage_bps_per_side=0.0, min_risk_bps=10.0)
    tr = simulate_signal(sig, df, costs)
    assert tr is not None
    assert tr.reason == "SL"
    assert tr.exit == 980.0
    assert tr.r_mult == -2.0


def test_eod_exit_at_1515_open():
    sig = _make_signal("LONG", entry=1000.0, stop=990.0)
    df = pd.DataFrame(
        [
            {"datetime": datetime(2026, 6, 1, 9, 30), "open": 1000.0, "high": 1005.0, "low": 995.0, "close": 1002.0},
            {"datetime": datetime(2026, 6, 1, 15, 15), "open": 1008.0, "high": 1012.0, "low": 1006.0, "close": 1010.0},
        ]
    )
    costs = CostModel(cost_bps_round_trip=0.0, slippage_bps_per_side=0.0, min_risk_bps=10.0)
    tr = simulate_signal(sig, df, costs, squareoff_time=time(15, 15))
    assert tr is not None
    assert tr.reason == "EOD"
    assert tr.exit == 1008.0


def test_trailing_stop_moves_to_breakeven_and_exits():
    sig = _make_signal("LONG", entry=1000.0, stop=990.0, trail=TrailRule(breakeven_at_r=1.0, trail_bars=2))
    df = pd.DataFrame(
        [
            {"datetime": datetime(2026, 6, 1, 9, 30), "open": 1000.0, "high": 1012.0, "low": 998.0, "close": 1011.0},
            {"datetime": datetime(2026, 6, 1, 9, 35), "open": 1011.0, "high": 1014.0, "low": 999.0, "close": 1001.0},
        ]
    )
    costs = CostModel(cost_bps_round_trip=0.0, slippage_bps_per_side=0.0, min_risk_bps=10.0)
    tr = simulate_signal(sig, df, costs)
    assert tr is not None
    assert tr.reason == "TRAIL"
    assert tr.exit == 1000.0
    assert tr.r_mult == 0.0


def test_metrics_na_under_30_trades_and_cost_r():
    m_small = compute_metrics([1.0, -1.0] * 10, cost_r_values=[0.1] * 20)
    assert m_small["trades"] == 20
    assert m_small["win_rate"] is None
    assert m_small["profit_factor"] is None
    assert m_small["total_cost_R"] == 2.0
    assert m_small["avg_cost_R"] == 0.1

    m_large = compute_metrics([1.0, -1.0] * 15, cost_r_values=[0.1] * 30)
    assert m_large["trades"] == 30
    assert m_large["win_rate"] == 50.0
    assert m_large["profit_factor"] == 1.0


def test_backtest_excludes_special_session_and_missing_bars():
    d1 = [
        {"datetime": datetime(2026, 6, 1, 9, 15) + timedelta(minutes=5 * i), "open": 22000.0, "high": 22020.0, "low": 21990.0, "close": 22010.0, "volume": 100}
        for i in range(10)
    ]
    d2 = [
        {"datetime": datetime(2026, 6, 2, 9, 15) + timedelta(minutes=5 * i), "open": 22000.0, "high": 22020.0, "low": 21990.0, "close": 22010.0, "volume": 100}
        for i in range(75)
        if i != 1
    ]
    d3 = []
    for i in range(75):
        if i == 5:
            continue
        ts = datetime(2026, 6, 3, 9, 15) + timedelta(minutes=5 * i)
        if i < 3:
            o, h, l, c = 22010.0, 22040.0, 22000.0, 22020.0
        elif i == 3:
            o, h, l, c = 22025.0, 22060.0, 22020.0, 22055.0
        else:
            o, h, l, c = 22055.0, 22065.0, 22050.0, 22060.0
        d3.append({"datetime": ts, "open": o, "high": h, "low": l, "close": c, "volume": 100})

    df = pd.DataFrame(d1 + d2 + d3)
    res = run_strategy_backtest(ORBStrategy(), "NIFTY", "5m", df, save_to_db=False)
    assert len(res["trades"]) == 0
    reasons = {e["date"]: e["reason"] for e in res["excluded_days"]}
    assert reasons == {
        "2026-06-01": "special_session",
        "2026-06-02": "missing_opening_range_bars",
        "2026-06-03": "missing_bars_during_trade",
    }


def test_yearly_calmar_worst_month_top5_and_daily_rules():
    times = [
        datetime(2023, 1, 10, 10, 0),
        datetime(2024, 2, 10, 10, 0),
        datetime(2025, 3, 10, 10, 0),
        datetime(2025, 3, 11, 10, 0),
        datetime(2026, 4, 10, 10, 0),
        datetime(2026, 4, 11, 10, 0),
    ]
    r_vals = [2.0, 2.0, -1.0, -2.0, 2.0, 1.5]
    m = compute_metrics(r_vals, risk_pct=1.0, entry_times=times)
    assert len(m["yearly"]) == 4
    assert m["worst_month"]["month"] == "2025-03"
    assert m["worst_month"]["total_R"] == -3.0
    assert m["calmar_ratio"] is not None
    # Removing top 5 leaves only -2.0 -> -2.0R
    assert m["without_top_5_expectancy_R"] == -2.0

    # Test fixed daily rules: max 2/day and stop at -2R
    t1 = SimulatedTrade("s", "NIFTY", "5m", "LONG", times[0], times[0], 100, 99, 102, times[0], 98, "SL", -2.0, -2.0)
    t2 = SimulatedTrade("s", "NIFTY", "5m", "LONG", times[0], times[0] + timedelta(minutes=30), 100, 99, 102, times[0], 99, "SL", -1.0, -1.0)
    kept = apply_fixed_daily_rules([t1, t2])
    assert len(kept) == 1  # stopped for the day after losing 2R

    sc = evaluate_scorecard(
        {"trades": 220, "max_drawdown_pct": -15.0, "yearly": [{"profitable": True}] * 3 + [{"profitable": False}], "without_top_5_expectancy_R": 0.1},
        {"expectancy_R": 0.2},
        {"expectancy_R": 0.15},
        {"expectancy_R": 0.18, "profit_factor": 1.4},
    )
    assert sc["passed"] is True


def test_vault_hiding_no_target_and_cost_filter(tmp_path):
    from app.db import ResearchLogRow, get_session, init_db
    from app.engine.metrics import evaluate_pre_vault_scorecard

    db_file = tmp_path / "res.db"
    init_db(db_file)
    # Build 2 days: one in middle (2025-06-02), one in vault (2026-06-02)
    rows = []
    for base in (datetime(2025, 6, 2, 9, 15), datetime(2026, 6, 2, 9, 15)):
        for i in range(75):
            ts = base + timedelta(minutes=5 * i)
            if i < 3:
                o, h, l, c = 22010.0, 22040.0, 22000.0, 22020.0
            elif i == 3:
                o, h, l, c = 22025.0, 22060.0, 22020.0, 22055.0
            else:
                o, h, l, c = 22055.0 + (i - 3) * 5, 22070.0 + (i - 3) * 5, 22050.0 + (i - 3) * 5, 22060.0 + (i - 3) * 5
            rows.append({"datetime": ts, "open": o, "high": h, "low": l, "close": c, "volume": 100})
    df = pd.DataFrame(rows)

    res = run_strategy_backtest(
        ORBStrategy(), "NIFTY", "5m", df, save_to_db=False, db_path=db_file, include_vault=False, log_research=True
    )
    assert res["vault"] is None
    assert res["vault_opened"] is False
    assert len(res["trades"]) == 1
    assert res["trades"][0]["entry_time"].year == 2025

    with get_session(db_file) as s:
        assert s.query(ResearchLogRow).count() == 1

    pv = evaluate_pre_vault_scorecard(
        {"trades": 210, "profit_factor": 1.35, "max_drawdown_pct": -18.0, "yearly": [{"year": 2023, "profitable": True}, {"year": 2024, "profitable": True}, {"year": 2025, "profitable": False}], "without_top_5_expectancy_R": 0.05},
        {"expectancy_R": 0.1},
        {"expectancy_R": 0.12},
    )
    assert pv["passed"] is True

    # Test max_cost_r filter skips high-cost trade
    sig_cost = Signal("cf", "NIFTY", "5m", "LONG", datetime(2025, 6, 2, 9, 30), 22055.0, "NEXT_OPEN", 22030.0, 0.0, None, datetime(2025, 6, 2, 10, 0), 50.0, "cf", max_cost_r=0.05)
    fut = df[df["datetime"] >= datetime(2025, 6, 2, 9, 30)].head(10)
    assert simulate_signal(sig_cost, fut, CostModel(cost_bps_round_trip=8.0, slippage_bps_per_side=1.0)) is None
