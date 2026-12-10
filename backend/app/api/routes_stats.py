"""Strategy metadata, stats, enable/disable, and parameter routes."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import BacktestRunRow, get_db_dep
from ..settings import get_settings, save_settings
from ..strategies.registry import load_strategies

router = APIRouter(prefix="/api/strategies", tags=["strategies"])


class TogglePayload(BaseModel):
    enabled: bool


class ParamsPayload(BaseModel):
    params: dict[str, Any]


@router.get("")
def list_strategies(db: Session = Depends(get_db_dep)) -> dict[str, Any]:
    cfg = get_settings()
    strats = load_strategies(cfg, only_enabled=False)
    items: list[dict[str, Any]] = []
    for name, inst in strats.items():
        latest_by_sym: dict[str, Any] = {}
        for sym in cfg.data.symbols:
            row = db.scalar(
                select(BacktestRunRow)
                .where(BacktestRunRow.strategy == name, BacktestRunRow.symbol == sym)
                .order_by(BacktestRunRow.created_at.desc())
                .limit(1)
            )
            if row is not None:
                latest_by_sym[sym] = {
                    "timeframe": row.timeframe,
                    "in_sample": json.loads(row.in_sample_stats),
                    "out_of_sample": json.loads(row.oos_stats),
                    "all": json.loads(row.all_stats),
                    "created_at": row.created_at.isoformat(),
                }
        items.append(
            {
                "name": name,
                "enabled": inst.enabled,
                "timeframes": inst.timeframes,
                "requires_filter": inst.requires_filter,
                "params": inst.params,
                "latest_runs": latest_by_sym,
            }
        )
    return {"strategies": items}


@router.post("/{name}/toggle")
def toggle_strategy(name: str, payload: TogglePayload) -> dict[str, Any]:
    cfg = get_settings()
    strats = load_strategies(cfg, only_enabled=False)
    if name not in strats:
        raise HTTPException(status_code=404, detail="Strategy not found")
    cfg.strategies.setdefault(name, {})["enabled"] = payload.enabled
    save_settings(cfg)
    get_settings(reload=True)
    return {"name": name, "enabled": payload.enabled}


@router.put("/{name}/params")
def update_strategy_params(name: str, payload: ParamsPayload) -> dict[str, Any]:
    cfg = get_settings()
    strats = load_strategies(cfg, only_enabled=False)
    if name not in strats:
        raise HTTPException(status_code=404, detail="Strategy not found")
    cfg.strategies.setdefault(name, {}).update(payload.params)
    save_settings(cfg)
    get_settings(reload=True)
    return {"name": name, "params": cfg.strategies[name]}
