"""CPR Pivot breakout strategy filtered by narrow CPR day type."""
from __future__ import annotations

from datetime import timedelta

from .base import Signal, Strategy, StrategyContext, TrailRule


class CPRBreakoutStrategy(Strategy):
    name = "cpr_breakout"
    timeframes = ["15m"]
    requires_filter = "narrow_cpr"
    default_params = {
        "enabled": False,
        "or_minutes": 15,
        "cpr_narrow_threshold_pct": 0.25,
        "rr": 2.0,
        "max_trades_per_day": 1,
        "trail_be_at_r": 1.0,
        "trail_bars": 2,
        "max_slippage_pts": 25.0,
        "valid_minutes": 30,
    }

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        day_df = ctx.today_df()
        if day_df.empty or not ctx.is_before_cutoff():
            return None

        threshold = float(self.params.get("cpr_narrow_threshold_pct", 0.25))
        if not ctx.check_filter("narrow_cpr", threshold_pct=threshold):
            return None

        cpr = ctx.cpr()
        if cpr is None:
            return None

        tf_min = int(ctx.timeframe.rstrip("m"))
        or_bars = max(1, int(self.params["or_minutes"]) // tf_min)
        if len(day_df) <= or_bars:
            return None

        or_slice = day_df.iloc[:or_bars]
        hi = max(float(or_slice["high"].max()), cpr.tc)
        lo = min(float(or_slice["low"].min()), cpr.bc)

        closes = day_df["close"].values
        first_idx = None
        side = None
        for idx in range(or_bars, len(day_df)):
            if closes[idx] > hi:
                first_idx = idx
                side = "LONG"
                break
            if closes[idx] < lo:
                first_idx = idx
                side = "SHORT"
                break

        if first_idx is None or first_idx != len(day_df) - 1:
            return None

        stop_px = cpr.bc if side == "LONG" else cpr.tc
        trail = TrailRule(
            breakeven_at_r=float(self.params["trail_be_at_r"]),
            trail_bars=int(self.params["trail_bars"]),
        )
        return Signal(
            strategy=self.name,
            symbol=ctx.symbol,
            timeframe=ctx.timeframe,
            side=side,  # type: ignore[arg-type]
            signal_time=ctx.current_time,
            entry_trigger=round(float(closes[-1]), 2),
            entry_mode="NEXT_OPEN",
            stop=round(float(stop_px), 2),
            rr_target=float(self.params["rr"]),
            trail=trail,
            valid_until=ctx.current_time + timedelta(minutes=int(self.params["valid_minutes"])),
            max_slippage_pts=float(self.params["max_slippage_pts"]),
            notes=f"Narrow CPR ({cpr.width_pct:.2f}%) + ORB breakout",
            filter_tag="narrow_cpr",
        )
