"""EMA Pullback trend-continuation strategy (9 vs 20 EMA)."""
from __future__ import annotations

from datetime import timedelta

from .base import Signal, Strategy, StrategyContext, TrailRule, compute_ema


class EMAPullbackStrategy(Strategy):
    name = "ema_pullback"
    timeframes = ["5m", "15m"]
    default_params = {
        "enabled": True,
        "ema_fast": 9,
        "ema_slow": 20,
        "skip_minutes": 30,
        "rr": 2.0,
        "max_trades_per_day": 1,
        "trail_be_at_r": 1.0,
        "trail_bars": 2,
        "max_slippage_pts": 25.0,
        "valid_minutes": 30,
    }

    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        all_df = ctx.tf_df()
        day_df = ctx.today_df()
        if all_df.empty or day_df.empty or not ctx.is_before_cutoff():
            return None

        tf_min = int(ctx.timeframe.rstrip("m"))
        skip_bars = max(1, int(self.params["skip_minutes"]) // tf_min)
        if len(day_df) <= skip_bars:
            return None

        ef_series = compute_ema(all_df["close"], int(self.params["ema_fast"]))
        es_series = compute_ema(all_df["close"], int(self.params["ema_slow"]))

        # Align indicators onto today's bars using trailing slice
        n_today = len(day_df)
        ef = ef_series.iloc[-n_today:].values
        es = es_series.iloc[-n_today:].values
        highs = day_df["high"].values
        lows = day_df["low"].values
        closes = day_df["close"].values

        first_idx = None
        side = None
        stop_px = None
        for j in range(skip_bars, n_today):
            if ef[j] > es[j] and lows[j] <= es[j] < closes[j]:
                first_idx = j
                side = "LONG"
                stop_px = float(lows[j])
                break
            if ef[j] < es[j] and highs[j] >= es[j] > closes[j]:
                first_idx = j
                side = "SHORT"
                stop_px = float(highs[j])
                break

        if first_idx is None or first_idx != n_today - 1:
            return None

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
            notes=(
                f"EMA({self.params['ema_fast']}/{self.params['ema_slow']}) pullback "
                f"with trend ({'bullish' if side == 'LONG' else 'bearish'})"
            ),
        )
