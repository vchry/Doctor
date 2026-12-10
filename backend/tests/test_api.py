"""FastAPI endpoint smoke tests."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_and_config_no_secrets():
    app = create_app(start_scheduler=False)
    with TestClient(app) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        rst = client.get("/api/status")
        assert rst.status_code == 200
        st_body = rst.json()
        assert "data_source" in st_body
        assert "latest_candle_age_seconds" in st_body

        rc = client.get("/api/config")
        assert rc.status_code == 200
        body = rc.json()
        assert "secrets" not in body["config"]
        assert "secrets_status" in body

        rs = client.get("/api/strategies")
        assert rs.status_code == 200
        names = {s["name"] for s in rs.json()["strategies"]}
        assert {"orb", "failed_orb", "ema_pullback", "cpr_breakout"}.issubset(names)
