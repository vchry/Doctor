"""Backtest execution and history API routes."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..data.store import CandleStore
from ..db import BacktestRunRow, get_db_dep
from ..engine.backtest import run_strategy_backtest
from ..engine.costs import CostModel
from ..settings import get_settings
from ..strategies.registry import load_strategies

router = APIRouter(prefix="/api/backtest", tags=["backtest"])


class BacktestRequest(BaseModel):
    strategy: str = "orb"
    symbol: str = "NIFTY"
    timeframe: str = "5m"
    start_date: str | None = None
    end_date: str | None = None
    cost_bps_round_trip: float | None = None
    slippage_bps_per_side: float | None = None
    params: dict[str, Any] | None = None
    save: bool = True


@router.post("/run")
def run_backtest_endpoint(req: BacktestRequest) -> dict[str, Any]:
    cfg = get_settings()
    strategies = load_strategies(cfg, only_enabled=False)
    if req.strategy not in strategies:
        raise HTTPException(status_code=404, detail=f"Unknown strategy: {req.strategy}")

    strat = strategies[req.strategy]
    if req.params:
        strat.params.update(req.params)

    store = CandleStore(settings=cfg)
    start_dt = datetime.fromisoformat(req.start_date) if req.start_date else None
    end_dt = datetime.fromisoformat(req.end_date) if req.end_date else None
    df = store.get_candles(req.symbol.upper(), req.timeframe, start=start_dt, end=end_dt)

    base_cost = CostModel.from_settings(cfg)
    costs = CostModel(
        cost_bps_round_trip=(
            req.cost_bps_round_trip
            if req.cost_bps_round_trip is not None
            else base_cost.cost_bps_round_trip
        ),
        slippage_bps_per_side=(
            req.slippage_bps_per_side
            if req.slippage_bps_per_side is not None
            else base_cost.slippage_bps_per_side
        ),
        min_risk_bps=base_cost.min_risk_bps,
        risk_pct_per_trade=base_cost.risk_pct_per_trade,
        last_verified=base_cost.last_verified,
    )

    return run_strategy_backtest(
        strategy=strat,
        symbol=req.symbol.upper(),
        timeframe=req.timeframe,
        candles_df=df,
        costs=costs,
        split=cfg.backtest.in_sample_split,
        settings=cfg,
        save_to_db=req.save,
    )


@router.get("/runs")
def list_backtest_runs(db: Session = Depends(get_db_dep)) -> dict[str, Any]:
    rows = db.scalars(select(BacktestRunRow).order_by(BacktestRunRow.created_at.desc()).limit(50)).all()
    return {
        "runs": [
            {
                "id": r.id,
                "strategy": r.strategy,
                "symbol": r.symbol,
                "timeframe": r.timeframe,
                "params": json.loads(r.params_json),
                "start_ts": r.start_ts.isoformat(),
                "end_ts": r.end_ts.isoformat(),
                "costs": json.loads(r.costs_json),
                "in_sample": json.loads(r.in_sample_stats),
                "out_of_sample": json.loads(r.oos_stats),
                "all": json.loads(r.all_stats),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }
