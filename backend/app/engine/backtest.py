"""Batch backtest runner using the exact same Strategy and simulate() path as live."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from ..data.calendar import interval_minutes, parse_hhmm
from ..db import BacktestRunRow, ResearchLogRow, get_session
from ..settings import ROOT_DIR, Settings, get_settings
from ..strategies.base import Strategy, build_context_at
from .costs import CostModel
from .metrics import compute_metrics, evaluate_pre_vault_scorecard, evaluate_scorecard, passes_gate_1
from .simulate import SimulatedTrade, simulate_signal

FIXED_MAX_TRADES_PER_DAY = 2
FIXED_DAILY_LOSS_STOP_R = 2.0


def _has_missing_bars_in_range(
    present_ts: set[datetime], start_ts: datetime, end_ts: datetime, bar_min: int
) -> bool:
    cur = start_ts
    step = timedelta(minutes=bar_min)
    while cur < end_ts:
        if cur not in present_ts:
            return True
        cur += step
    return False


def apply_fixed_daily_rules(
    trades: list[SimulatedTrade],
    max_trades_per_day: int = FIXED_MAX_TRADES_PER_DAY,
    daily_loss_stop_r: float = FIXED_DAILY_LOSS_STOP_R,
) -> list[SimulatedTrade]:
    """Apply fixed rules: max 2 trades/day and stop for the day after losing 2R."""
    filtered: list[SimulatedTrade] = []
    cur_day: date | None = None
    day_count = 0
    day_r = 0.0

    for t in trades:
        t_day = t.entry_time.date()
        if t_day != cur_day:
            cur_day = t_day
            day_count = 0
            day_r = 0.0
        if day_count >= max_trades_per_day or day_r <= -daily_loss_stop_r:
            continue
        filtered.append(t)
        day_count += 1
        day_r += t.r_mult
    return filtered


def _stats_from_trades(trades: list[SimulatedTrade], risk_pct: float) -> dict[str, Any]:
    return compute_metrics(
        [t.r_mult for t in trades],
        risk_pct=risk_pct,
        cost_r_values=[t.cost_r for t in trades],
        entry_times=[t.entry_time for t in trades],
    )


def _parse_period_bounds(cfg: Settings) -> dict[str, tuple[date, date]]:
    periods = cfg.backtest.periods
    return {
        name: (date.fromisoformat(bounds[0]), date.fromisoformat(bounds[1]))
        for name, bounds in periods.items()
        if len(bounds) == 2
    }


def _append_vault_log(
    strategy: str,
    symbol: str,
    timeframe: str,
    params: dict[str, Any],
    vault_stats: dict[str, Any],
) -> None:
    log_path = ROOT_DIR / "docs" / "vault_log.md"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not log_path.exists():
        log_path.write_text("# Vault Access Log\n\n| Timestamp (UTC) | Strategy | Symbol | TF | Params | Trades | Exp (R) | PF |\n|---|---|---|---|---|---:|---:|---:|\n", encoding="utf-8")
    pf = vault_stats.get("profit_factor")
    pf_s = f"{pf:.2f}" if pf is not None else "n/a"
    line = (
        f"| {datetime.utcnow().isoformat(timespec='seconds')} | {strategy} | {symbol} | {timeframe} | "
        f"`{json.dumps(params, sort_keys=True)}` | {vault_stats.get('trades', 0)} | "
        f"{vault_stats.get('expectancy_R', 0.0):+.3f} | {pf_s} |\n"
    )
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line)


def run_strategy_backtest(
    strategy: Strategy,
    symbol: str,
    timeframe: str,
    candles_df: pd.DataFrame,
    costs: CostModel | None = None,
    split: float = 0.70,
    settings: Settings | None = None,
    save_to_db: bool = False,
    db_path: Path | str | None = None,
    include_vault: bool = False,
    log_research: bool = False,
    extra_15m_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    cfg = settings or get_settings()
    cost_model = costs or CostModel.from_settings(cfg)
    bar_min = interval_minutes(timeframe)
    open_t = parse_hhmm(cfg.session.market_open)
    close_t = parse_hhmm(cfg.session.market_close)
    entry_cutoff = parse_hhmm(cfg.session.entry_cutoff)
    squareoff = parse_hhmm(cfg.session.squareoff_time)
    max_per_day = int(strategy.params.get("max_trades_per_day", 1))
    or_minutes = int(strategy.params.get("or_minutes", 15))
    full_session_bars = int(
        (datetime.combine(date.today(), close_t) - datetime.combine(date.today(), open_t)).total_seconds()
        // (bar_min * 60)
    )

    period_bounds = _parse_period_bounds(cfg)
    oldest_b = period_bounds.get("oldest")
    middle_b = period_bounds.get("middle")
    vault_b = period_bounds.get("vault")

    if candles_df is None or candles_df.empty:
        empty_m = compute_metrics([], cost_model.risk_pct_per_trade)
        return {
            "strategy": strategy.name,
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "trades": [],
            "excluded_days": [],
            "all": empty_m,
            "in_sample": empty_m,
            "out_of_sample": empty_m,
            "oldest": empty_m,
            "middle": empty_m,
            "vault": None,
            "vault_opened": include_vault,
            "pre_vault": empty_m,
            "pre_vault_scorecard": evaluate_pre_vault_scorecard(empty_m, empty_m, empty_m),
            "rules_comparison": {"baseline": empty_m, "with_daily_rules": empty_m},
            "scorecard": evaluate_scorecard(empty_m, empty_m, empty_m, empty_m),
            "passes_gate_1": False,
        }

    df = candles_df.copy()
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.sort_values("datetime").reset_index(drop=True)
    df["date"] = df["datetime"].dt.date

    # Hide vault data completely unless --vault is passed
    if not include_vault and middle_b is not None:
        df = df[df["date"] <= middle_b[1]].reset_index(drop=True)
        if df.empty:
            empty_m = compute_metrics([], cost_model.risk_pct_per_trade)
            return {
                "strategy": strategy.name,
                "symbol": symbol.upper(),
                "timeframe": timeframe,
                "trades": [],
                "excluded_days": [],
                "all": empty_m,
                "in_sample": empty_m,
                "out_of_sample": empty_m,
                "oldest": empty_m,
                "middle": empty_m,
                "vault": None,
                "vault_opened": include_vault,
                "pre_vault": empty_m,
                "pre_vault_scorecard": evaluate_pre_vault_scorecard(empty_m, empty_m, empty_m),
                "rules_comparison": {"baseline": empty_m, "with_daily_rules": empty_m},
                "scorecard": evaluate_scorecard(empty_m, empty_m, empty_m, empty_m),
                "passes_gate_1": False,
            }

    df_15m = None
    if extra_15m_df is not None and not extra_15m_df.empty:
        df_15m = extra_15m_df.copy()
        df_15m["datetime"] = pd.to_datetime(df_15m["datetime"])
        df_15m = df_15m.sort_values("datetime").reset_index(drop=True)
        df_15m["date"] = df_15m["datetime"].dt.date

    trades: list[SimulatedTrade] = []
    excluded_days: list[dict[str, str]] = []

    day_groups = list(df.groupby("date"))
    day_15m_map = {d: g for d, g in df_15m.groupby("date")} if df_15m is not None else {}

    for idx_day, (day, day_df) in enumerate(day_groups):
        day_str = day.isoformat()
        present_ts = set(pd.to_datetime(day_df["datetime"]).dt.to_pydatetime())

        if day_str in cfg.data.special_sessions or len(present_ts) < (full_session_bars // 2):
            excluded_days.append({"date": day_str, "reason": "special_session"})
            continue

        or_start = datetime.combine(day, open_t)
        or_end = or_start + timedelta(minutes=or_minutes)
        if _has_missing_bars_in_range(present_ts, or_start, or_end, bar_min):
            excluded_days.append({"date": day_str, "reason": "missing_opening_range_bars"})
            continue

        # Slice a trailing 65-trading-day window so build_context_at stays fast & strictly causal
        win_start = max(0, idx_day - 65)
        ctx_df = pd.concat([day_groups[k][1] for k in range(win_start, idx_day + 1)], ignore_index=True)
        candles_map: dict[str, pd.DataFrame] = {timeframe: ctx_df}
        if df_15m is not None:
            ctx_15_parts = [day_15m_map[day_groups[k][0]] for k in range(win_start, idx_day + 1) if day_groups[k][0] in day_15m_map]
            if ctx_15_parts:
                candles_map["15m"] = pd.concat(ctx_15_parts, ignore_index=True)

        day_trades = 0
        day_excluded_for_trade_gap = False
        for row in day_df.itertuples(index=False):
            if day_trades >= max_per_day:
                break
            close_ts = row.datetime.to_pydatetime() + timedelta(minutes=bar_min)
            ctx = build_context_at(
                symbol=symbol,
                timeframe=timeframe,
                candles_by_tf=candles_map,
                candle_close_time=close_ts,
                bar_minutes=bar_min,
                entry_cutoff=entry_cutoff,
                squareoff_time=squareoff,
            )
            sig = strategy.on_candle_close(ctx)
            if sig is None:
                continue
            future = day_df[day_df["datetime"] >= sig.signal_time]
            trade = simulate_signal(
                sig,
                future,
                costs=cost_model,
                squareoff_time=squareoff,
                bar_minutes=bar_min,
            )
            if trade is not None:
                if _has_missing_bars_in_range(present_ts, trade.entry_time, trade.exit_time, bar_min):
                    excluded_days.append({"date": day_str, "reason": "missing_bars_during_trade"})
                    day_excluded_for_trade_gap = True
                    break
                trades.append(trade)
                day_trades += 1
        if day_excluded_for_trade_gap:
            continue

    rp = cost_model.risk_pct_per_trade
    all_stats = _stats_from_trades(trades, rp)

    # Fixed date periods from config.yaml
    if oldest_b and middle_b and vault_b:
        oldest_trades = [t for t in trades if oldest_b[0] <= t.entry_time.date() <= oldest_b[1]]
        middle_trades = [t for t in trades if middle_b[0] <= t.entry_time.date() <= middle_b[1]]
        pre_vault_trades = oldest_trades + middle_trades
        vault_trades = [t for t in trades if vault_b[0] <= t.entry_time.date() <= vault_b[1]] if include_vault else []
    else:
        c1 = int(len(trades) * 0.40)
        c2 = int(len(trades) * 0.70)
        oldest_trades = trades[:c1]
        middle_trades = trades[c1:c2]
        pre_vault_trades = oldest_trades + middle_trades
        vault_trades = trades[c2:] if include_vault else []

    oldest_stats = _stats_from_trades(oldest_trades, rp)
    middle_stats = _stats_from_trades(middle_trades, rp)
    pre_vault_stats = _stats_from_trades(pre_vault_trades, rp)
    vault_stats = _stats_from_trades(vault_trades, rp) if include_vault else None

    is_stats = pre_vault_stats
    oos_stats = vault_stats if vault_stats is not None else compute_metrics([], rp)

    ruled_trades = apply_fixed_daily_rules(trades)
    ruled_stats = _stats_from_trades(ruled_trades, rp)
    pre_vault_sc = evaluate_pre_vault_scorecard(pre_vault_stats, oldest_stats, middle_stats)
    scorecard = evaluate_scorecard(all_stats, oldest_stats, middle_stats, oos_stats)

    if include_vault and vault_stats is not None:
        _append_vault_log(strategy.name, symbol.upper(), timeframe, strategy.params, vault_stats)

    gate1 = passes_gate_1(is_stats, oos_stats, all_stats) if include_vault else False
    result = {
        "strategy": strategy.name,
        "symbol": symbol.upper(),
        "timeframe": timeframe,
        "params": strategy.params,
        "start_ts": df["datetime"].iloc[0].to_pydatetime().isoformat(),
        "end_ts": df["datetime"].iloc[-1].to_pydatetime().isoformat(),
        "costs": cost_model.to_dict(),
        "trades": [asdict(t) for t in trades],
        "excluded_days": excluded_days,
        "all": all_stats,
        "in_sample": is_stats,
        "out_of_sample": oos_stats,
        "oldest": oldest_stats,
        "middle": middle_stats,
        "pre_vault": pre_vault_stats,
        "vault": vault_stats,
        "vault_opened": include_vault,
        "pre_vault_scorecard": pre_vault_sc,
        "rules_comparison": {
            "baseline": all_stats,
            "with_daily_rules": ruled_stats,
        },
        "scorecard": scorecard,
        "passes_gate_1": gate1,
    }

    if log_research:
        with get_session(db_path) as session:
            session.add(
                ResearchLogRow(
                    ts=datetime.utcnow(),
                    strategy=strategy.name,
                    symbol=symbol.upper(),
                    timeframe=timeframe,
                    params_json=json.dumps(strategy.params, sort_keys=True),
                    periods_json=json.dumps(cfg.backtest.periods),
                    vault_opened=include_vault,
                    summary_json=json.dumps(
                        {
                            "pre_vault_trades": pre_vault_stats["trades"],
                            "pre_vault_exp_R": pre_vault_stats["expectancy_R"],
                            "pre_vault_pass": pre_vault_sc["passed"],
                            "vault_exp_R": vault_stats["expectancy_R"] if vault_stats else None,
                        }
                    ),
                )
            )
            session.commit()

    if save_to_db:
        with get_session(db_path) as session:
            row = BacktestRunRow(
                strategy=strategy.name,
                symbol=symbol.upper(),
                timeframe=timeframe,
                params_json=json.dumps(strategy.params),
                start_ts=df["datetime"].iloc[0].to_pydatetime(),
                end_ts=df["datetime"].iloc[-1].to_pydatetime(),
                costs_json=json.dumps(cost_model.to_dict()),
                in_sample_stats=json.dumps(is_stats),
                oos_stats=json.dumps(oos_stats),
                all_stats=json.dumps(all_stats),
                created_at=datetime.utcnow(),
            )
            session.add(row)
            session.commit()
            result["run_id"] = row.id

    return result
