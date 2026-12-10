"""Failed ORB (fakeout reversal) strategy."""
from __future__ import annotations

from datetime import timedelta

from .base import Signal, Strategy, StrategyContext, TrailRule


class FailedORBStrategy(Strategy):
    name = "failed_orb"
    timeframes = ["5m", "15m"]
    default_params = {
        "enabled": True,
        "or_minutes": 15,
        "fail_bars": 3,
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

        tf_min = int(ctx.timeframe.rstrip("m"))
        or_bars = max(1, int(self.params["or_minutes"]) // tf_min)
        fail_bars = int(self.params["fail_bars"])
        if len(day_df) <= or_bars + 1:
            return None

        or_slice = day_df.iloc[:or_bars]
        hi = float(or_slice["high"].max())
        lo = float(or_slice["low"].min())
        closes = day_df["close"].values
        highs = day_df["high"].values
        lows = day_df["low"].values

        broke = 0
        ext = None
        bj = None
        trigger_idx = None
        side = None
        stop_px = None

        for j in range(or_bars, len(day_df)):
            if broke == 0:
                if closes[j] > hi:
                    broke, ext, bj = 1, float(highs[j]), j
                elif closes[j] < lo:
                    broke, ext, bj = -1, float(lows[j]), j
            else:
                ext = max(ext, float(highs[j])) if broke == 1 else min(ext, float(lows[j]))
                if broke == 1 and closes[j] < hi:
                    trigger_idx = j
                    side = "SHORT"
                    stop_px = ext
                    break
                if broke == -1 and closes[j] > lo:
                    trigger_idx = j
                    side = "LONG"
                    stop_px = ext
                    break
                if j - bj >= fail_bars:
                    return None  # Breakout held; no fakeout

        if trigger_idx is None or trigger_idx != len(day_df) - 1:
            return None

        close_px = float(closes[-1])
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
            entry_trigger=round(close_px, 2),
            entry_mode="NEXT_OPEN",
            stop=round(float(stop_px), 2),
            rr_target=float(self.params["rr"]),
            trail=trail,
            valid_until=ctx.current_time + timedelta(minutes=int(self.params["valid_minutes"])),
            max_slippage_pts=float(self.params["max_slippage_pts"]),
            notes=f"Failed ORB fakeout reversal back inside {round(lo, 1)}-{round(hi, 1)}",
        )
