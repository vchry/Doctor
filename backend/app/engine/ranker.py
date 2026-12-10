"""Signal ranker: scores setups, applies confluence (1 vote per strategy), OOS filter, and daily caps."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import time, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..db import BacktestRunRow, get_session
from ..settings import Settings, get_settings
from ..strategies.base import Signal


@dataclass
class RankedSignal:
    signal: Signal
    score: float
    confluence_count: int
    oos_expectancy: float | None
    oos_trades: int | None
    oos_win_rate: float | None
    hidden_reason: str | None = None
    confluence_notes: str = ""


def load_latest_oos_stats(
    strategy: str, symbol: str, db_path: Path | str | None = None
) -> dict[str, Any] | None:
    with get_session(db_path) as session:
        stmt = (
            select(BacktestRunRow)
            .where(
                BacktestRunRow.strategy == strategy,
                BacktestRunRow.symbol == symbol.upper(),
            )
            .order_by(BacktestRunRow.created_at.desc())
            .limit(1)
        )
        row = session.scalar(stmt)
        if row is None:
            return None
        return json.loads(row.oos_stats or "{}")


def score_signal(
    sig: Signal,
    all_recent_signals: list[Signal],
    oos_stats: dict[str, Any] | None,
    confluence_window_minutes: int = 20,
) -> tuple[float, int, str]:
    """Compute a 0..100 setup quality score.

    Same strategy on 5m and 15m counts as one vote (unique strategy names only).
    """
    score = 45.0

    # 1. Strategy quality from latest OOS backtest (up to +25 / -20)
    if oos_stats and oos_stats.get("trades", 0) > 0:
        exp = float(oos_stats.get("expectancy_R", 0.0))
        raw_pf = oos_stats.get("profit_factor")
        pf = float(raw_pf) if raw_pf is not None else 1.0
        score += max(-15.0, min(15.0, exp * 40.0))
        score += max(-5.0, min(10.0, (pf - 1.0) * 10.0))

    # 2. Confluence: distinct other strategies agreeing on same symbol & side within window
    window = timedelta(minutes=confluence_window_minutes)
    agreeing = {
        other.strategy
        for other in all_recent_signals
        if other.strategy != sig.strategy
        and other.symbol == sig.symbol
        and other.side == sig.side
        and abs((other.signal_time - sig.signal_time).total_seconds()) <= window.total_seconds()
    }
    conf_count = len(agreeing)
    score += min(20.0, conf_count * 12.0)

    # 3. Reward-to-risk bonus (up to +10)
    score += min(10.0, max(0.0, (sig.rr_target - 1.0) * 5.0))

    # 4. Day-type fit bonus (+5)
    if sig.filter_tag == "narrow_cpr":
        score += 5.0

    # 5. Late-day penalty (after 13:30 IST)
    if sig.signal_time.time() >= time(13, 30):
        score -= 10.0

    clamped = round(max(0.0, min(100.0, score)), 1)
    conf_note = f"Confluence: {', '.join(sorted(agreeing))}" if agreeing else ""
    return clamped, conf_count, conf_note


def rank_and_filter_signals(
    candidates: list[Signal],
    existing_today_count_by_symbol: dict[str, int],
    active_count_by_symbol: dict[str, int],
    recent_signals: list[Signal] | None = None,
    settings: Settings | None = None,
    db_path: Path | str | None = None,
) -> list[RankedSignal]:
    cfg = settings or get_settings()
    pool = list(recent_signals or []) + list(candidates)
    ranked: list[RankedSignal] = []

    for sig in candidates:
        oos = load_latest_oos_stats(sig.strategy, sig.symbol, db_path=db_path)
        oos_exp = float(oos["expectancy_R"]) if oos and oos.get("trades", 0) > 0 else None
        oos_trades = int(oos["trades"]) if oos and oos.get("trades", 0) > 0 else None
        raw_wr = oos.get("win_rate") if oos else None
        oos_wr = float(raw_wr) if raw_wr is not None else None

        sc, conf_count, conf_note = score_signal(
            sig, pool, oos, confluence_window_minutes=cfg.ranker.confluence_window_minutes
        )

        hidden_reason: str | None = None
        if cfg.ranker.require_positive_oos and oos_exp is not None and oos_exp <= 0:
            hidden_reason = "Negative OOS expectancy"

        ranked.append(
            RankedSignal(
                signal=sig,
                score=sc,
                confluence_count=conf_count,
                oos_expectancy=oos_exp,
                oos_trades=oos_trades,
                oos_win_rate=oos_wr,
                hidden_reason=hidden_reason,
                confluence_notes=conf_note,
            )
        )

    # Sort highest score first
    ranked.sort(key=lambda r: r.score, reverse=True)

    # Enforce per-symbol active cap and daily cap
    sym_today = dict(existing_today_count_by_symbol)
    sym_active = dict(active_count_by_symbol)
    for r in ranked:
        if r.hidden_reason is not None:
            continue
        sym = r.signal.symbol
        if sym_active.get(sym, 0) >= cfg.ranker.max_active_per_symbol:
            r.hidden_reason = "Active card cap reached"
            continue
        if sym_today.get(sym, 0) >= cfg.ranker.max_cards_per_symbol_per_day:
            r.hidden_reason = "Daily card cap reached"
            continue
        sym_active[sym] = sym_active.get(sym, 0) + 1
        sym_today[sym] = sym_today.get(sym, 0) + 1

    return ranked
