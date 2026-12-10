"""Opening Range Breakout (ORB) strategy."""
from __future__ import annotations

from datetime import timedelta

from .base import Signal, Strategy, StrategyContext, TrailRule


class ORBStrategy(Strategy):
    name = "orb"
    timeframes = ["5m", "15m"]
    default_params = {
        "enabled": True,
        "or_minutes": 15,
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
        # Need opening range formed + at least 1 closed breakout candle
        if len(day_df) <= or_bars:
            return None

        or_slice = day_df.iloc[:or_bars]
        hi = float(or_slice["high"].max())
        lo = float(or_slice["low"].min())
        if hi <= lo:
            return None

        # Only fire on the FIRST breakout candle of the day (no look-ahead)
        closes = day_df["close"].values
        first_break_idx = None
        side = None
        for idx in range(or_bars, len(day_df)):
            if closes[idx] > hi:
                first_break_idx = idx
                side = "LONG"
                break
            if closes[idx] < lo:
                first_break_idx = idx
                side = "SHORT"
                break

        # Must be the JUST-CLOSED candle (last row of day_df)
        if first_break_idx is None or first_break_idx != len(day_df) - 1:
            return None

        last_row = day_df.iloc[-1]
        close_px = float(last_row["close"])
        stop_px = lo if side == "LONG" else hi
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
            stop=round(stop_px, 2),
            rr_target=float(self.params["rr"]),
            trail=trail,
            valid_until=ctx.current_time + timedelta(minutes=int(self.params["valid_minutes"])),
            max_slippage_pts=float(self.params["max_slippage_pts"]),
            notes=f"ORB {self.params['or_minutes']}m breakout ({'above ' + str(round(hi, 1)) if side == 'LONG' else 'below ' + str(round(lo, 1))})",
        )
