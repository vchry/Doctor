"""FastAPI application, WebSocket live feed, and candle-close scheduler."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from .alerts.telegram import TelegramNotifier
from .api.routes_backtest import router as backtest_router
from .api.routes_config import router as config_router
from .api.routes_signals import router as signals_router
from .api.routes_stats import router as stats_router
from .data.angel_one import AngelOneProvider
from .data.base import resample_5m_to_15m
from .data.calendar import is_market_open, is_trading_day, now_ist
from .data.fyers import FyersProvider
from .data.yahoo import YahooProvider
from .db import SignalRow, get_session, init_db
from .engine.live import LiveEngine
from .settings import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in self.active:
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


ws_manager = ConnectionManager()


def create_app(start_scheduler: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg = get_settings()
        init_db()

        telegram = TelegramNotifier(cfg)
        loop = asyncio.get_running_loop()

        def handle_engine_event(payload: dict[str, Any]) -> None:
            loop.create_task(ws_manager.broadcast(payload))
            ev_type = payload.get("type")
            if ev_type == "signal_created" and payload.get("signal"):
                telegram.send_signal_card(payload["signal"])
            elif ev_type == "signal_resolved":
                telegram.send_signal_resolution(payload)

        sec_status = cfg.secrets.masked_status()
        angel = AngelOneProvider(cfg) if sec_status["angel_configured"] else None
        fyers = FyersProvider(cfg) if sec_status["fyers_configured"] else None
        yahoo = YahooProvider()

        engine = LiveEngine(
            settings=cfg,
            option_provider=angel,
            on_event=handle_engine_event,
        )
        if cfg.data.primary_provider == "angel_one" and angel is not None:
            engine.data_source = "angel_one"
        elif cfg.data.primary_provider == "fyers" and fyers is not None:
            engine.data_source = "fyers"
        else:
            engine.data_source = cfg.data.fallback_provider

        app.state.live_engine = engine
        app.state.telegram = telegram
        app.state.ws_manager = ws_manager

        scheduler: AsyncIOScheduler | None = None
        if start_scheduler:
            scheduler = AsyncIOScheduler(timezone="Asia/Kolkata")

            async def morning_prep() -> None:
                cur = now_ist()
                if not is_trading_day(cur.date(), cfg):
                    return
                if angel is not None:
                    try:
                        angel.refresh_instrument_master()
                        angel.login()
                        engine.login_status = "OK"
                    except Exception as exc:  # noqa: BLE001
                        engine.login_status = "ERROR"
                        engine.last_error = str(exc)
                        telegram.send_outage_alert(f"Morning login failed: {type(exc).__name__}", cur)

            async def poll_candle_close() -> None:
                cur = now_ist()
                if not is_market_open(cur, cfg):
                    return
                engine.last_poll_at = cur
                provider = yahoo
                if cfg.data.primary_provider == "angel_one" and angel is not None:
                    provider = angel
                elif cfg.data.primary_provider == "fyers" and fyers is not None:
                    provider = fyers

                engine.data_source = provider.name

                try:
                    if provider is angel and angel is not None:
                        angel._ensure_login()
                        engine.login_status = "OK"
                except Exception as exc:  # noqa: BLE001
                    engine.login_status = "ERROR"
                    engine.last_error = str(exc)
                    telegram.send_outage_alert(f"Login failed: {type(exc).__name__}", cur)
                    if fyers is not None:
                        provider = fyers
                        engine.data_source = provider.name
                    else:
                        provider = yahoo
                        engine.data_source = provider.name

                for sym in cfg.data.symbols:
                    try:
                        df_5m = provider.get_candles(sym, "5m", cur - timedelta(days=2), cur)
                        if df_5m.empty:
                            engine.data_status = "STALE"
                            continue
                        closed_5m = df_5m[df_5m["datetime"] + timedelta(minutes=5) <= cur]
                        if closed_5m.empty:
                            continue
                        engine.store.upsert_candles(sym, "5m", closed_5m)
                        latest_5m_close = closed_5m["datetime"].iloc[-1].to_pydatetime() + timedelta(minutes=5)
                        engine.process_candle_close(sym, "5m", latest_5m_close)

                        df_15m = resample_5m_to_15m(closed_5m)
                        if not df_15m.empty:
                            engine.store.upsert_candles(sym, "15m", df_15m)
                            latest_15m_close = df_15m["datetime"].iloc[-1].to_pydatetime() + timedelta(minutes=15)
                            engine.process_candle_close(sym, "15m", latest_15m_close)
                    except Exception as exc:  # noqa: BLE001
                        engine.data_status = "STALE"
                        engine.last_error = str(exc)
                        telegram.send_outage_alert(f"Candle fetch error ({sym}): {type(exc).__name__}", cur)

            async def eod_summary() -> None:
                cur = now_ist()
                if not is_trading_day(cur.date(), cfg):
                    return
                day_start = datetime.combine(cur.date(), datetime.min.time())
                with get_session() as session:
                    rows = session.scalars(
                        select(SignalRow).where(
                            SignalRow.signal_time >= day_start,
                            SignalRow.hidden_reason.is_(None),
                        )
                    ).all()
                total_r = sum(r.paper_trade.r_mult for r in rows if r.paper_trade is not None)
                lines = [
                    f"SetupScout Daily Summary ({cur.date().isoformat()})",
                    f"Signals shown: {len(rows)} | Paper total: {total_r:+.2f}R",
                ]
                for r in rows:
                    pt = r.paper_trade
                    res_str = f"{pt.reason} {pt.r_mult:+.2f}R" if pt else r.status
                    lines.append(f"- {r.symbol} {r.side} ({r.strategy}): {res_str}")
                telegram.send_text("\n".join(lines))

            scheduler.add_job(morning_prep, "cron", hour="9", minute="0")
            scheduler.add_job(poll_candle_close, "cron", minute="*/5", second="5")
            scheduler.add_job(eod_summary, "cron", hour="15", minute="31")
            scheduler.start()
            if is_market_open(now_ist(), cfg):
                engine.last_poll_at = now_ist()
                loop.create_task(poll_candle_close())

        yield

        if scheduler is not None:
            scheduler.shutdown(wait=False)

    app = FastAPI(title="SetupScout API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(signals_router)
    app.include_router(backtest_router)
    app.include_router(stats_router)
    app.include_router(config_router)

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "time_ist": now_ist().isoformat()}

    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        await ws_manager.connect(websocket)
        try:
            await websocket.send_json(
                {"type": "status", "status": app.state.live_engine.status_snapshot()}
            )
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            ws_manager.disconnect(websocket)

    return app


app = create_app(start_scheduler=True)
