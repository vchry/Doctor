"""Approximate option guide derived from Angel One instrument master (never hardcoded)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any

from ..data.angel_one import AngelOneProvider
from ..data.calendar import now_ist
from ..settings import Settings, get_settings


@dataclass(frozen=True)
class OptionGuide:
    underlying: str
    option_type: str             # CE | PE
    strike: int | None
    expiry: str | None
    lot_size: int | None
    trading_symbol: str | None
    token: str | None
    live_premium: float | None
    approx_sl: float | None
    assumed_delta: float
    is_approximate: bool = True
    disclaimer: str = "Approximate guide only — not backtested; option spreads & slippage are higher."

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_expiry(exp_str: str) -> date | None:
    for fmt in ("%d%b%Y", "%Y-%m-%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(exp_str.upper(), fmt).date()
        except ValueError:
            continue
    return None


def suggest_option(
    symbol: str,
    side: str,
    index_entry: float,
    index_risk_pts: float,
    provider: AngelOneProvider | None = None,
    settings: Settings | None = None,
) -> OptionGuide:
    cfg = settings or get_settings()
    opt_type = "CE" if side == "LONG" else "PE"
    delta = cfg.options.assumed_atm_delta
    sym = symbol.upper()

    master = provider.load_instrument_master() if provider else []
    today = now_ist().date()

    # Filter NFO OPTIDX contracts for this underlying
    contracts: list[tuple[date, float, dict[str, Any]]] = []
    for row in master:
        if (
            row.get("exch_seg") == "NFO"
            and row.get("instrumenttype") == "OPTIDX"
            and str(row.get("name", "")).upper() == sym
            and str(row.get("symbol", "")).upper().endswith(opt_type)
        ):
            exp_d = _parse_expiry(str(row.get("expiry", "")))
            if exp_d is None or exp_d < today:
                continue
            try:
                # Angel master stores strike * 100 in paise
                raw_strike = float(row.get("strike", 0))
                strike_val = raw_strike / 100.0 if raw_strike > 100000 else raw_strike
            except (TypeError, ValueError):
                continue
            contracts.append((exp_d, strike_val, row))

    if not contracts:
        return OptionGuide(
            underlying=sym,
            option_type=opt_type,
            strike=None,
            expiry=None,
            lot_size=None,
            trading_symbol=f"{sym} ATM {opt_type} (load instrument master)",
            token=None,
            live_premium=None,
            approx_sl=None,
            assumed_delta=delta,
        )

    expiries = sorted({c[0] for c in contracts})
    chosen_exp = expiries[0]
    if cfg.options.expiry_preference == "nearest_monthly":
        # Pick last expiry in the nearest expiry month
        first_month = (chosen_exp.year, chosen_exp.month)
        month_exps = [e for e in expiries if (e.year, e.month) == first_month]
        chosen_exp = month_exps[-1]

    exp_contracts = [c for c in contracts if c[0] == chosen_exp]
    strikes = sorted({c[1] for c in exp_contracts})
    step = min((b - a for a, b in zip(strikes, strikes[1:]) if b > a), default=50.0)

    atm_strike = min(strikes, key=lambda s: abs(s - index_entry))
    target_strike = atm_strike
    if cfg.options.moneyness == "ITM_1":
        target_strike = atm_strike - step if opt_type == "CE" else atm_strike + step
        if target_strike not in strikes:
            target_strike = atm_strike

    chosen_row = min(exp_contracts, key=lambda c: abs(c[1] - target_strike))[2]
    trading_symbol = str(chosen_row.get("symbol"))
    token = str(chosen_row.get("token"))
    lot_size = int(chosen_row.get("lotsize")) if chosen_row.get("lotsize") else None

    live_prem: float | None = None
    approx_sl: float | None = None
    if provider is not None:
        try:
            live_prem = provider.get_ltp(trading_symbol, exchange="NFO", token=token)
        except Exception:  # noqa: BLE001
            live_prem = None
    if live_prem is not None:
        approx_sl = round(max(0.5, live_prem - delta * index_risk_pts), 1)

    return OptionGuide(
        underlying=sym,
        option_type=opt_type,
        strike=int(round(target_strike)),
        expiry=chosen_exp.isoformat(),
        lot_size=lot_size,
        trading_symbol=trading_symbol,
        token=token,
        live_premium=round(live_prem, 1) if live_prem is not None else None,
        approx_sl=approx_sl,
        assumed_delta=delta,
    )
