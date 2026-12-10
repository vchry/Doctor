"""Single-source-of-truth trade simulator used by backtest, replay, and live tracker."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

import pandas as pd

from ..strategies.base import Signal
from .costs import CostModel


@dataclass(frozen=True)
class SimulatedTrade:
    strategy: str
    symbol: str
    timeframe: str
    side: str
    signal_time: datetime
    entry_time: datetime
    entry: float
    stop: float
    target: float
    exit_time: datetime
    exit: float
    reason: str          # SL | TP | TRAIL | EOD
    r_mult: float
    net_pct: float
    cost_r: float = 0.0
    skipped_reason: str | None = None


def simulate_signal(
    signal: Signal,
    future_candles: pd.DataFrame,
    costs: CostModel,
    squareoff_time: time = time(15, 15),
    bar_minutes: int = 5,
) -> SimulatedTrade | None:
    """Simulate a single signal over strictly subsequent candles (same day).

    `future_candles` must have columns `datetime, open, high, low, close`
    with `datetime >= signal.signal_time` (i.e. candles starting at or after signal close).
    """
    if future_candles is None or future_candles.empty:
        return None

    sig_date = signal.signal_time.date()
    df = future_candles.copy()
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df[(df["datetime"].dt.date == sig_date) & (df["datetime"] >= signal.signal_time)]
    df = df.sort_values("datetime").reset_index(drop=True)
    if df.empty:
        return None

    side_sign = 1 if signal.side == "LONG" else -1
    opens = df["open"].values
    highs = df["high"].values
    lows = df["low"].values
    closes = df["close"].values
    dts = [ts.to_pydatetime() for ts in df["datetime"]]

    eff_squareoff = signal.squareoff_override or squareoff_time

    # 1. Determine entry bar and fill price
    entry_idx: int | None = None
    raw_entry: float | None = None

    for idx in range(len(df)):
        bar_open_time = dts[idx]
        if bar_open_time > signal.valid_until or (
            not signal.exit_at_close and bar_open_time.time() >= eff_squareoff
        ):
            return None

        o_px = float(opens[idx])
        h_px = float(highs[idx])
        l_px = float(lows[idx])

        if signal.entry_mode == "NEXT_OPEN":
            if signal.max_slippage_pts > 0:
                adverse_gap = (o_px - signal.entry_trigger) * side_sign
                if adverse_gap > signal.max_slippage_pts:
                    return None
            entry_idx = idx
            raw_entry = o_px
            break
        elif signal.entry_mode == "STOP_ABOVE":
            if o_px >= signal.entry_trigger:
                if signal.max_slippage_pts > 0 and (o_px - signal.entry_trigger) > signal.max_slippage_pts:
                    return None
                entry_idx = idx
                raw_entry = o_px
                break
            if h_px >= signal.entry_trigger:
                entry_idx = idx
                raw_entry = signal.entry_trigger
                break
        elif signal.entry_mode == "STOP_BELOW":
            if o_px <= signal.entry_trigger:
                if signal.max_slippage_pts > 0 and (signal.entry_trigger - o_px) > signal.max_slippage_pts:
                    return None
                entry_idx = idx
                raw_entry = o_px
                break
            if l_px <= signal.entry_trigger:
                entry_idx = idx
                raw_entry = signal.entry_trigger
                break

    if entry_idx is None or raw_entry is None:
        return None

    entry_px = costs.apply_entry_slippage(raw_entry, side_sign)
    initial_stop = float(signal.stop)
    risk = (entry_px - initial_stop) * side_sign
    if risk <= 0 or (risk / entry_px * 1e4) < costs.min_risk_bps:
        return None

    target_px = (
        entry_px + side_sign * signal.rr_target * risk
        if signal.rr_target and signal.rr_target > 0
        else None
    )
    active_stop = initial_stop
    trailed = False
    breakeven_hit = False

    exit_px: float | None = None
    reason = "EOD"
    exit_idx = len(df) - 1

    # 2. Walk candle-by-candle from entry_idx
    for k in range(entry_idx, len(df)):
        bar_dt = dts[k]
        o_px = float(opens[k])
        h_px = float(highs[k])
        l_px = float(lows[k])
        c_px = float(closes[k])

        if k > entry_idx and not signal.exit_at_close and bar_dt.time() >= eff_squareoff:
            exit_px = o_px
            reason = "EOD"
            exit_idx = k
            break

        # Update trailing stop ONLY from prior closed candles (k > entry_idx)
        if k > entry_idx and signal.trail is not None:
            prev_h = float(highs[k - 1])
            prev_l = float(lows[k - 1])
            if side_sign == 1:
                if (prev_h - entry_px) >= signal.trail.breakeven_at_r * risk:
                    breakeven_hit = True
                if breakeven_hit:
                    if entry_px > active_stop:
                        active_stop = entry_px
                        trailed = True
                    lookback_start = max(entry_idx, k - signal.trail.trail_bars)
                    trail_lvl = float(lows[lookback_start:k].min())
                    if trail_lvl > active_stop:
                        active_stop = trail_lvl
                        trailed = True
            else:
                if (entry_px - prev_l) >= signal.trail.breakeven_at_r * risk:
                    breakeven_hit = True
                if breakeven_hit:
                    if entry_px < active_stop:
                        active_stop = entry_px
                        trailed = True
                    lookback_start = max(entry_idx, k - signal.trail.trail_bars)
                    trail_lvl = float(highs[lookback_start:k].max())
                    if trail_lvl < active_stop:
                        active_stop = trail_lvl
                        trailed = True

        # Check stop BEFORE target (pessimistic fill: stop wins ties)
        if side_sign == 1:
            if l_px <= active_stop:
                exit_px = min(active_stop, o_px) if k > entry_idx else min(active_stop, raw_entry)
                reason = "TRAIL" if trailed else "SL"
                exit_idx = k
                break
            if target_px is not None and h_px >= target_px:
                exit_px = target_px
                reason = "TP"
                exit_idx = k
                break
        else:
            if h_px >= active_stop:
                exit_px = max(active_stop, o_px) if k > entry_idx else max(active_stop, raw_entry)
                reason = "TRAIL" if trailed else "SL"
                exit_idx = k
                break
            if target_px is not None and l_px <= target_px:
                exit_px = target_px
                reason = "TP"
                exit_idx = k
                break

        if signal.exit_at_close and bar_dt.time() >= eff_squareoff:
            exit_px = c_px
            reason = "EOD"
            exit_idx = k
            break

    if exit_px is None:
        exit_px = float(closes[-1])
        reason = "EOD"
        exit_idx = len(df) - 1

    exit_adj = costs.apply_exit_slippage(exit_px, side_sign)
    cost = costs.round_trip_cost(entry_px)
    slip_pts = abs(entry_px - raw_entry) + abs(exit_adj - exit_px)
    total_cost_r = (cost + slip_pts) / risk
    if signal.max_cost_r is not None and total_cost_r > signal.max_cost_r:
        return None
    pnl = side_sign * (exit_adj - entry_px) - cost
    r_mult = pnl / risk
    net_pct = pnl / entry_px * 100.0

    return SimulatedTrade(
        strategy=signal.strategy,
        symbol=signal.symbol,
        timeframe=signal.timeframe,
        side=signal.side,
        signal_time=signal.signal_time,
        entry_time=dts[entry_idx],
        entry=round(entry_px, 2),
        stop=round(initial_stop, 2),
        target=round(target_px, 2) if target_px is not None else 0.0,
        exit_time=dts[exit_idx] + timedelta(minutes=bar_minutes if reason in {"SL", "TP", "TRAIL"} else 0),
        exit=round(exit_adj, 2),
        reason=reason,
        r_mult=round(r_mult, 4),
        net_pct=round(net_pct, 4),
        cost_r=round(total_cost_r, 4),
    )
