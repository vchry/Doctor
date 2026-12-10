"""Fixed hypothesis strategies H1-H5 (run once, no tuning) per docs/hypotheses.md."""
from __future__ import annotations

from dataclasses import replace
from datetime import time, timedelta

import numpy as np
import pandas as pd

from ..data.base import resample_5m_to_15m
from .base import Signal, Strategy, StrategyContext, TrailRule, compute_ema
from .cpr_pivot import CPRBreakoutStrategy
from .ema_pullback import EMAPullbackStrategy
from .failed_orb import FailedORBStrategy
from .orb import ORBStrategy


class ORBTrailStrategy(Strategy):
    """H1: ORB 09:15-09:30, no target, +1R breakeven then 3-bar trail, exit 15:15."""

    name = "orb_trail"
    timeframes = ["5m"]
    default_params = {
        "enabled": False,
        "or_minutes": 15,
        "rr": 0.0,
        "max_trades_per_day": 1,
        "trail_be_at_r": 1.0,
        "trail_bars": 3,
        "max_slippage_pts": 25.0,
        "valid_minutes": 30,
    }

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        base = ORBStrategy(params=self.params).on_candle_close(ctx)
        if base is None:
            return None
        return replace(
            base,
            strategy=self.name,
            rr_target=0.0,
            trail=TrailRule(breakeven_at_r=1.0, trail_bars=3),
            notes="H1 orb_trail: +1R BE then 3-bar trail",
        )


class ORBWideStrategy(Strategy):
    """H2: ORB (2R target) only when OR width >= 75th pct of prior 60 trading days."""

    name = "orb_wide"
    timeframes = ["5m"]
    default_params = {
        "enabled": False,
        "or_minutes": 15,
        "rr": 2.0,
        "max_trades_per_day": 1,
        "lookback_days": 60,
        "percentile": 75,
        "max_slippage_pts": 25.0,
        "valid_minutes": 30,
    }

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        base = ORBStrategy(params=self.params).on_candle_close(ctx)
        if base is None:
            return None

        day_df = ctx.today_df()
        all_df = ctx.tf_df()
        or_bars = max(1, int(self.params["or_minutes"]) // 5)
        if len(day_df) < or_bars:
            return None

        today_width = float(day_df["high"].iloc[:or_bars].max() - day_df["low"].iloc[:or_bars].min())
        today_date = ctx.current_time.date()
        dates = pd.to_datetime(all_df["datetime"]).dt.date
        hist = all_df.loc[dates < today_date]
        if hist.empty:
            return None

        hist_dates = pd.to_datetime(hist["datetime"]).dt.date
        widths: list[float] = []
        for _, grp in hist.groupby(hist_dates):
            if len(grp) >= or_bars:
                w = float(grp["high"].iloc[:or_bars].max() - grp["low"].iloc[:or_bars].min())
                widths.append(w)
        widths = widths[-int(self.params["lookback_days"]) :]
        if not widths:
            return None
        thresh = float(np.percentile(widths, float(self.params["percentile"])))
        if today_width < thresh:
            return None

        return replace(
            base,
            strategy=self.name,
            trail=None,
            notes=f"H2 orb_wide: OR {today_width:.1f} >= P75 {thresh:.1f}",
        )


class LateMomentumStrategy(Strategy):
    """H3: r1 = close(09:40)/prev_close - 1; enter 15:00 open if |r1|>=0.10%; SL 0.30%; exit 15:25 close."""

    name = "late_momentum"
    timeframes = ["5m"]
    default_params = {
        "enabled": False,
        "min_abs_r1": 0.0010,
        "stop_pct": 0.0030,
        "max_trades_per_day": 1,
        "max_slippage_pts": 50.0,
        "valid_minutes": 15,
    }

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        # Fire on close of the 14:55 candle (current_time == 15:00)
        if ctx.current_time.time() != time(15, 0):
            return None

        day_df = ctx.today_df()
        prev_df = ctx.prev_day_df()
        if day_df.empty or prev_df.empty:
            return None

        prev_close = float(prev_df["close"].iloc[-1])
        times = pd.to_datetime(day_df["datetime"]).dt.time
        bar_0940 = day_df.loc[times == time(9, 40)]
        if bar_0940.empty or prev_close <= 0:
            return None

        c_0940 = float(bar_0940["close"].iloc[0])
        r1 = c_0940 / prev_close - 1.0
        if abs(r1) < float(self.params["min_abs_r1"]):
            return None

        side = "LONG" if r1 > 0 else "SHORT"
        ref_px = float(day_df["close"].iloc[-1])
        stop_pct = float(self.params["stop_pct"])
        stop_px = ref_px * (1.0 - stop_pct) if side == "LONG" else ref_px * (1.0 + stop_pct)

        return Signal(
            strategy=self.name,
            symbol=ctx.symbol,
            timeframe=ctx.timeframe,
            side=side,  # type: ignore[arg-type]
            signal_time=ctx.current_time,
            entry_trigger=round(ref_px, 2),
            entry_mode="NEXT_OPEN",
            stop=round(stop_px, 2),
            rr_target=0.0,
            trail=None,
            valid_until=ctx.current_time + timedelta(minutes=15),
            max_slippage_pts=float(self.params["max_slippage_pts"]),
            notes=f"H3 late_momentum: r1={r1*100:+.2f}%",
            squareoff_override=time(15, 25),
            exit_at_close=True,
        )


def _cost_filter_wrap(base_cls: type[Strategy], strat_name: str, ctx: StrategyContext, params: dict) -> Signal | None:
    sig = base_cls(params=params).on_candle_close(ctx)
    if sig is None:
        return None
    return replace(sig, strategy=strat_name, max_cost_r=0.25, notes=f"H4 cost<=0.25R | {sig.notes}")


class CostFilterORB(Strategy):
    name = "cost_filter_orb"
    timeframes = ["5m"]
    default_params = {**ORBStrategy.default_params, "enabled": False}

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        return _cost_filter_wrap(ORBStrategy, self.name, ctx, self.params)


class CostFilterFailedORB(Strategy):
    name = "cost_filter_failed_orb"
    timeframes = ["5m"]
    default_params = {**FailedORBStrategy.default_params, "enabled": False}

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        return _cost_filter_wrap(FailedORBStrategy, self.name, ctx, self.params)


class CostFilterEMAPullback(Strategy):
    name = "cost_filter_ema_pullback"
    timeframes = ["5m"]
    default_params = {**EMAPullbackStrategy.default_params, "enabled": False}

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        return _cost_filter_wrap(EMAPullbackStrategy, self.name, ctx, self.params)


class CostFilterCPRBreakout(Strategy):
    name = "cost_filter_cpr_breakout"
    timeframes = ["5m"]
    default_params = {**CPRBreakoutStrategy.default_params, "enabled": False}

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        return _cost_filter_wrap(CPRBreakoutStrategy, self.name, ctx, self.params)


class ORBTrendStrategy(Strategy):
    """H5: ORB (2R target) filtered by 15m EMA9 vs EMA20 and prev day close vs open."""

    name = "orb_trend"
    timeframes = ["5m"]
    default_params = {
        "enabled": False,
        "or_minutes": 15,
        "rr": 2.0,
        "max_trades_per_day": 1,
        "max_slippage_pts": 25.0,
        "valid_minutes": 30,
    }

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        base = ORBStrategy(params=self.params).on_candle_close(ctx)
        if base is None:
            return None

        prev_df = ctx.prev_day_df()
        if prev_df.empty:
            return None
        prev_open = float(prev_df["open"].iloc[0])
        prev_close = float(prev_df["close"].iloc[-1])

        df_15m = ctx.candles_by_tf.get("15m")
        if df_15m is None or df_15m.empty:
            df_5m = ctx.tf_df("5m")
            df_15m = resample_5m_to_15m(df_5m)
        if df_15m.empty or len(df_15m) < 20:
            return None

        ema9 = float(compute_ema(df_15m["close"], 9).iloc[-1])
        ema20 = float(compute_ema(df_15m["close"], 20).iloc[-1])

        if base.side == "LONG" and not (ema9 > ema20 and prev_close > prev_open):
            return None
        if base.side == "SHORT" and not (ema9 < ema20 and prev_close < prev_open):
            return None

        return replace(
            base,
            strategy=self.name,
            trail=None,
            notes=f"H5 orb_trend: 15m EMA9/20 + prev day {'bull' if base.side == 'LONG' else 'bear'}",
        )
