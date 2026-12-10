"""Config and system status routes (secrets are never returned)."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..db import ConfigSnapshotRow, get_session
from ..settings import Settings, get_settings, save_settings

router = APIRouter(prefix="/api", tags=["config"])


class ConfigUpdatePayload(BaseModel):
    costs: dict[str, Any] | None = None
    ranker: dict[str, Any] | None = None
    options: dict[str, Any] | None = None
    alerts: dict[str, Any] | None = None


@router.get("/config")
def get_config() -> dict[str, Any]:
    cfg = get_settings()
    return {
        "config": cfg.public_dict(),
        "secrets_status": cfg.secrets.masked_status(),
    }


@router.put("/config")
def update_config(payload: ConfigUpdatePayload) -> dict[str, Any]:
    cfg = get_settings()
    data = cfg.public_dict()
    for section in ("costs", "ranker", "options", "alerts"):
        patch = getattr(payload, section)
        if patch:
            data[section].update(patch)
    updated = Settings(**data, secrets=cfg.secrets)
    save_settings(updated)
    get_settings(reload=True)

    with get_session() as session:
        session.add(ConfigSnapshotRow(config_json=json.dumps(updated.public_dict())))
        session.commit()

    return {"config": updated.public_dict()}


@router.get("/status")
def get_status(request: Request) -> dict[str, Any]:
    engine = request.app.state.live_engine
    return engine.status_snapshot()
