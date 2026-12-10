"""Strategy ABC, Signal, TrailRule, StrategyContext, and indicator helpers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Literal

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class TrailRule:
    """Trailing stop rule applied candle by candle using only closed candles."""
    breakeven_at_r: float = 1.0
    trail_bars: int = 2

    def to_dict(self) -> dict[str, Any]:
        return {"breakeven_at_r": self.breakeven_at_r, "trail_bars": self.trail_bars}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TrailRule | None":
        if not data:
            return None
        return cls(
            breakeven_at_r=float(data.get("breakeven_at_r", 1.0)),
            trail_bars=int(data.get("trail_bars", 2)),
        )


@dataclass(frozen=True)
class Signal:
    strategy: str
    symbol: str
    timeframe: str
    side: Literal["LONG", "SHORT"]
    signal_time: datetime       # close time of the candle that produced it
    entry_trigger: float        # price level; entry valid at/after this
    entry_mode: Literal["NEXT_OPEN", "STOP_ABOVE", "STOP_BELOW"]
    stop: float
    rr_target: float
    trail: TrailRule | None
    valid_until: datetime
    max_slippage_pts: float
    notes: str
    filter_tag: str | None = None
    max_cost_r: float | None = None
    squareoff_override: time | None = None
    exit_at_close: bool = False

    @property
    def risk_pts(self) -> float:
        return abs(self.entry_trigger - self.stop)

    @property
    def target_price(self) -> float:
        sign = 1 if self.side == "LONG" else -1
        return self.entry_trigger + sign * self.rr_target * self.risk_pts


@dataclass(frozen=True)
class CPRLevels:
    pivot: float
    bc: float
    tc: float
    width_pct: float
    prev_high: float
    prev_low: float
    prev_close: float

    @property
    def is_narrow(self) -> bool:
        return self.width_pct <= 0.25


def compute_cpr(prev_day_df: pd.DataFrame) -> CPRLevels | None:
    if prev_day_df is None or prev_day_df.empty:
        return None
    h = float(prev_day_df["high"].max())
    l = float(prev_day_df["low"].min())
    c = float(prev_day_df["close"].iloc[-1])
    pivot = (h + l + c) / 3.0
    bc = (h + l) / 2.0
    tc = 2.0 * pivot - bc
    lo_cpr, hi_cpr = min(bc, tc), max(bc, tc)
    width_pct = ((hi_cpr - lo_cpr) / pivot * 100.0) if pivot > 0 else 0.0
    return CPRLevels(
        pivot=pivot,
        bc=lo_cpr,
        tc=hi_cpr,
        width_pct=width_pct,
        prev_high=h,
        prev_low=l,
        prev_close=c,
    )


def compute_ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    if df.empty:
        return pd.Series(dtype=float)
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False).mean()


@dataclass
class StrategyContext:
    """Immutable view of market data up to the just-closed candle (no look-ahead)."""

    symbol: str
    timeframe: str
    current_time: datetime          # close time of the latest closed candle
    candles_by_tf: dict[str, pd.DataFrame]
    entry_cutoff: time = time(14, 45)
    squareoff_time: time = time(15, 15)
    _day_cache: dict[str, pd.DataFrame] = field(default_factory=dict, repr=False)

    def tf_df(self, timeframe: str | None = None) -> pd.DataFrame:
        tf = timeframe or self.timeframe
        df = self.candles_by_tf.get(tf)
        if df is None or df.empty:
            return pd.DataFrame(columns=["datetime", "open", "high", "low", "close", "volume"])
        return df

    def today_df(self, timeframe: str | None = None) -> pd.DataFrame:
        tf = timeframe or self.timeframe
        if tf not in self._day_cache:
            df = self.tf_df(tf)
            if df.empty:
                self._day_cache[tf] = df
            else:
                today = self.current_time.date()
                mask = pd.to_datetime(df["datetime"]).dt.date == today
                self._day_cache[tf] = df.loc[mask].reset_index(drop=True)
        return self._day_cache[tf]

    def prev_day_df(self, timeframe: str | None = None) -> pd.DataFrame:
        df = self.tf_df(timeframe)
        if df.empty:
            return df
        today = self.current_time.date()
        dates = pd.to_datetime(df["datetime"]).dt.date
        prev_dates = dates[dates < today]
        if prev_dates.empty:
            return df.iloc[0:0]
        last_prev_date = prev_dates.max()
        return df.loc[dates == last_prev_date].reset_index(drop=True)

    def cpr(self, timeframe: str | None = None) -> CPRLevels | None:
        return compute_cpr(self.prev_day_df(timeframe))

    def check_filter(self, filter_name: str, threshold_pct: float = 0.25) -> bool:
        if filter_name == "narrow_cpr":
            cpr = self.cpr()
            return cpr is not None and cpr.width_pct <= threshold_pct
        if filter_name == "wide_cpr":
            cpr = self.cpr()
            return cpr is not None and cpr.width_pct > threshold_pct
        return True

    def is_before_cutoff(self, candle_close_time: datetime | None = None) -> bool:
        t = (candle_close_time or self.current_time).time()
        return t <= self.entry_cutoff


def build_context_at(
    symbol: str,
    timeframe: str,
    candles_by_tf: dict[str, pd.DataFrame],
    candle_close_time: datetime,
    bar_minutes: int,
    entry_cutoff: time = time(14, 45),
    squareoff_time: time = time(15, 15),
) -> StrategyContext:
    """Slice all timeframes strictly to candles whose close <= candle_close_time."""
    sliced: dict[str, pd.DataFrame] = {}
    for tf, df in candles_by_tf.items():
        if df is None or df.empty:
            sliced[tf] = df
            continue
        tf_min = int(tf.rstrip("m")) if tf.endswith("m") else bar_minutes
        close_col = pd.to_datetime(df["datetime"]) + timedelta(minutes=tf_min)
        sliced[tf] = df.loc[close_col <= candle_close_time].reset_index(drop=True)
    return StrategyContext(
        symbol=symbol.upper(),
        timeframe=timeframe,
        current_time=candle_close_time,
        candles_by_tf=sliced,
        entry_cutoff=entry_cutoff,
        squareoff_time=squareoff_time,
    )


class Strategy(ABC):
    name: str = ""
    timeframes: list[str] = ["5m"]
    requires_filter: str | None = None
    default_params: dict[str, Any] = {}

    def __init__(self, params: dict[str, Any] | None = None):
        merged = dict(self.default_params)
        if params:
            merged.update(params)
        self.params: dict[str, Any] = merged
        self.enabled: bool = bool(merged.get("enabled", True))

    @abstractmethod
    def on_candle_close(self, ctx: StrategyContext) -> Signal | None:
        """Evaluate the just-closed candle and return Signal or None."""
        ...
