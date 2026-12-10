"""Cost and slippage model (always on)."""
from __future__ import annotations

from dataclasses import dataclass

from ..settings import Settings, get_settings


@dataclass(frozen=True)
class CostModel:
    cost_bps_round_trip: float = 8.0
    slippage_bps_per_side: float = 1.0
    min_risk_bps: float = 10.0
    risk_pct_per_trade: float = 1.0
    last_verified: str = "2026-01-01"

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "CostModel":
        cfg = (settings or get_settings()).costs
        return cls(
            cost_bps_round_trip=cfg.cost_bps_round_trip,
            slippage_bps_per_side=cfg.slippage_bps_per_side,
            min_risk_bps=cfg.min_risk_bps,
            risk_pct_per_trade=cfg.risk_pct_per_trade,
            last_verified=cfg.last_verified,
        )

    def apply_entry_slippage(self, price: float, side_sign: int) -> float:
        slip = self.slippage_bps_per_side / 1e4
        return price * (1.0 + side_sign * slip)

    def apply_exit_slippage(self, price: float, side_sign: int) -> float:
        slip = self.slippage_bps_per_side / 1e4
        return price * (1.0 - side_sign * slip)

    def round_trip_cost(self, entry_price: float) -> float:
        return entry_price * (self.cost_bps_round_trip / 1e4)

    def to_dict(self) -> dict[str, float | str]:
        return {
            "cost_bps_round_trip": self.cost_bps_round_trip,
            "slippage_bps_per_side": self.slippage_bps_per_side,
            "min_risk_bps": self.min_risk_bps,
            "risk_pct_per_trade": self.risk_pct_per_trade,
            "last_verified": self.last_verified,
        }
