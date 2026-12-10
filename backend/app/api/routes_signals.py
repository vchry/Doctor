"""Signals, history, manual trade journal, and candles API routes."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..data.calendar import now_ist
from ..data.store import CandleStore
from ..db import ManualTradeRow, SignalRow, get_db_dep
from ..engine.live import OPEN_STATUSES
from ..engine.ranker import load_latest_oos_stats

router = APIRouter(prefix="/api", tags=["signals"])


class ManualTradePayload(BaseModel):
    taken: bool
    user_entry: float | None = None
    user_exit: float | None = None
    user_note: str = ""


def _serialize_signal(row: SignalRow) -> dict[str, Any]:
    oos = load_latest_oos_stats(row.strategy, row.symbol)
    guide = json.loads(row.option_guide_json) if row.option_guide_json else None
    trail = json.loads(row.trail_json) if row.trail_json else None
    pt = row.paper_trade
    mt = row.manual_trade
    return {
        "id": row.id,
        "strategy": row.strategy,
        "symbol": row.symbol,
        "timeframe": row.timeframe,
        "side": row.side,
        "signal_time": row.signal_time.isoformat(),
        "entry_trigger": row.entry_trigger,
        "entry_mode": row.entry_mode,
        "stop": row.stop,
        "target": row.target,
        "rr_target": row.rr_target,
        "trail": trail,
        "valid_until": row.valid_until.isoformat(),
        "max_slippage_pts": row.max_slippage_pts,
        "score": row.score,
        "notes": row.notes,
        "status": row.status,
        "hidden_reason": row.hidden_reason,
        "option_guide": guide,
        "oos_stats": oos,
        "paper_trade": (
            {
                "entry_time": pt.entry_time.isoformat(),
                "entry": pt.entry,
                "exit_time": pt.exit_time.isoformat(),
                "exit": pt.exit,
                "reason": pt.reason,
                "r_mult": pt.r_mult,
                "net_pct": pt.net_pct,
            }
            if pt
            else None
        ),
        "manual_trade": (
            {
                "taken": mt.taken,
                "user_entry": mt.user_entry,
                "user_exit": mt.user_exit,
                "user_note": mt.user_note,
                "updated_at": mt.updated_at.isoformat(),
            }
            if mt
            else None
        ),
    }


@router.get("/signals/live")
def get_live_signals(db: Session = Depends(get_db_dep)) -> dict[str, Any]:
    today_start = datetime.combine(now_ist().date(), datetime.min.time())
    rows = db.scalars(
        select(SignalRow)
        .where(
            SignalRow.signal_time >= today_start,
            SignalRow.hidden_reason.is_(None),
        )
        .order_by(SignalRow.score.desc(), SignalRow.signal_time.desc())
    ).all()

    by_symbol: dict[str, dict[str, Any] | None] = {"NIFTY": None, "BANKNIFTY": None}
    for r in rows:
        if r.symbol in by_symbol and by_symbol[r.symbol] is None and r.status in OPEN_STATUSES:
            by_symbol[r.symbol] = _serialize_signal(r)

    # Fallback: if no open signal, show most recent today signal for context if any
    for r in rows:
        if r.symbol in by_symbol and by_symbol[r.symbol] is None:
            by_symbol[r.symbol] = _serialize_signal(r)

    return {"cards": by_symbol, "today_count": len(rows)}


@router.get("/signals/history")
def get_signal_history(
    symbol: str | None = None,
    strategy: str | None = None,
    limit: int = Query(default=200, le=1000),
    db: Session = Depends(get_db_dep),
) -> dict[str, Any]:
    stmt = select(SignalRow).order_by(SignalRow.signal_time.desc()).limit(limit)
    if symbol:
        stmt = stmt.where(SignalRow.symbol == symbol.upper())
    if strategy:
        stmt = stmt.where(SignalRow.strategy == strategy)
    rows = db.scalars(stmt).all()
    return {"signals": [_serialize_signal(r) for r in rows]}


@router.post("/signals/{signal_id}/manual")
def record_manual_trade(
    signal_id: int,
    payload: ManualTradePayload,
    db: Session = Depends(get_db_dep),
) -> dict[str, Any]:
    sig = db.get(SignalRow, signal_id)
    if sig is None:
        raise HTTPException(status_code=404, detail="Signal not found")

    mt = db.scalar(select(ManualTradeRow).where(ManualTradeRow.signal_id == signal_id))
    if mt is None:
        mt = ManualTradeRow(
            signal_id=signal_id,
            taken=payload.taken,
            user_entry=payload.user_entry,
            user_exit=payload.user_exit,
            user_note=payload.user_note,
            updated_at=now_ist(),
        )
        db.add(mt)
    else:
        mt.taken = payload.taken
        mt.user_entry = payload.user_entry
        mt.user_exit = payload.user_exit
        mt.user_note = payload.user_note
        mt.updated_at = now_ist()

    if not payload.taken and sig.status in OPEN_STATUSES:
        sig.status = "SKIPPED"

    db.commit()
    db.refresh(sig)
    return {"signal": _serialize_signal(sig)}


@router.get("/signals/export.csv")
def export_signals_csv(db: Session = Depends(get_db_dep)) -> StreamingResponse:
    rows = db.scalars(select(SignalRow).order_by(SignalRow.signal_time.desc())).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "signal_time",
            "symbol",
            "timeframe",
            "strategy",
            "side",
            "entry_trigger",
            "stop",
            "target",
            "score",
            "status",
            "paper_exit_reason",
            "paper_r",
            "manual_taken",
            "manual_note",
        ]
    )
    for r in rows:
        pt = r.paper_trade
        mt = r.manual_trade
        writer.writerow(
            [
                r.id,
                r.signal_time.isoformat(),
                r.symbol,
                r.timeframe,
                r.strategy,
                r.side,
                r.entry_trigger,
                r.stop,
                r.target,
                r.score,
                r.status,
                pt.reason if pt else "",
                pt.r_mult if pt else "",
                mt.taken if mt else "",
                mt.user_note if mt else "",
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=setupscout_journal.csv"},
    )


@router.get("/candles/{symbol}")
def get_candles(
    symbol: str,
    interval: str = "5m",
    limit: int = Query(default=200, le=2000),
) -> dict[str, Any]:
    store = CandleStore()
    df = store.get_candles(symbol.upper(), interval, limit=limit)
    candles = [
        {
            "time": int(row.datetime.timestamp()),
            "iso": row.datetime.isoformat(),
            "open": float(row.open),
            "high": float(row.high),
            "low": float(row.low),
            "close": float(row.close),
            "volume": float(row.volume),
        }
        for row in df.itertuples(index=False)
    ]
    return {"symbol": symbol.upper(), "interval": interval, "candles": candles}
