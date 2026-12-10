"""Live engine: candle-close evaluation, signal lifecycle, tracking, and restart safety."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable

import pandas as pd
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..data.angel_one import AngelOneProvider
from ..data.calendar import interval_minutes, is_market_open, now_ist, parse_hhmm
from ..data.store import CandleStore
from ..db import PaperTradeRow, SignalEventRow, SignalRow, get_session
from ..settings import Settings, get_settings
from ..strategies.base import Signal, TrailRule, build_context_at
from ..strategies.registry import load_strategies
from .costs import CostModel
from .options import suggest_option
from .ranker import RankedSignal, rank_and_filter_signals
from .simulate import simulate_signal

logger = logging.getLogger(__name__)

OPEN_STATUSES = {"NEW", "WAITING_TRIGGER", "ACTIVE"}
TRACKABLE_STATUSES = {"NEW", "WAITING_TRIGGER", "ACTIVE", "SHADOW"}
TERMINAL_STATUSES = {"HIT_TARGET", "HIT_STOP", "TRAILED_OUT", "EOD_EXIT", "EXPIRED", "SKIPPED"}

REASON_TO_STATUS = {
    "TP": "HIT_TARGET",
    "SL": "HIT_STOP",
    "TRAIL": "TRAILED_OUT",
    "EOD": "EOD_EXIT",
}


class LiveEngine:
    def __init__(
        self,
        settings: Settings | None = None,
        db_path: Path | str | None = None,
        option_provider: AngelOneProvider | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    ):
        self.settings = settings or get_settings()
        self.db_path = db_path
        self.store = CandleStore(db_path=db_path, settings=self.settings)
        self.option_provider = option_provider
        self.on_event = on_event
        self.data_source: str = self.settings.data.primary_provider
        self.data_status: str = "IDLE"
        self.login_status: str = "UNVERIFIED"
        self.last_candle_processed_at: datetime | None = None
        self.last_poll_at: datetime | None = None
        self.last_error: str | None = None

    def _latest_stored_candle_time(self) -> datetime | None:
        latest: datetime | None = None
        for sym in self.settings.data.symbols:
            ts = self.store.latest_timestamp(sym, "5m")
            if ts is not None and (latest is None or ts > latest):
                latest = ts
        return latest

    def status_snapshot(self, now: datetime | None = None) -> dict[str, Any]:
        cur = now or now_ist()
        market_open = is_market_open(cur, self.settings)
        sleep_warning = False
        if market_open and self.last_poll_at is not None:
            gap_min = (cur - self.last_poll_at).total_seconds() / 60.0
            if gap_min > self.settings.session.stale_after_minutes:
                sleep_warning = True

        latest_ts = self.last_candle_processed_at or self._latest_stored_candle_time()
        age_seconds: int | None = None
        if latest_ts is not None:
            age_seconds = max(0, int((cur - latest_ts).total_seconds()))

        return {
            "market_open": market_open,
            "data_source": self.data_source,
            "data_status": self.data_status,
            "login_status": self.login_status,
            "last_candle_time": latest_ts.isoformat() if latest_ts else None,
            "latest_candle_age_seconds": age_seconds,
            "sleep_warning": sleep_warning,
            "last_error": self.last_error,
            "server_time_ist": cur.isoformat(),
        }

    def _emit(self, payload: dict[str, Any]) -> None:
        if self.on_event is None:
            return
        try:
            self.on_event(payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Event callback failed: %s", exc)

    def _today_context(self, day_start: datetime) -> tuple[dict[str, int], dict[str, int], list[Signal]]:
        today_counts: dict[str, int] = {}
        active_counts: dict[str, int] = {}
        recent_signals: list[Signal] = []
        with get_session(self.db_path) as session:
            rows = session.scalars(
                select(SignalRow).where(SignalRow.signal_time >= day_start)
            ).all()
            for r in rows:
                recent_signals.append(
                    Signal(
                        strategy=r.strategy,
                        symbol=r.symbol,
                        timeframe=r.timeframe,
                        side=r.side,  # type: ignore[arg-type]
                        signal_time=r.signal_time,
                        entry_trigger=r.entry_trigger,
                        entry_mode=r.entry_mode,  # type: ignore[arg-type]
                        stop=r.stop,
                        rr_target=r.rr_target,
                        trail=TrailRule.from_dict(json.loads(r.trail_json) if r.trail_json else None),
                        valid_until=r.valid_until,
                        max_slippage_pts=r.max_slippage_pts,
                        notes=r.notes,
                    )
                )
                if r.hidden_reason is None:
                    today_counts[r.symbol] = today_counts.get(r.symbol, 0) + 1
                    if r.status in OPEN_STATUSES:
                        active_counts[r.symbol] = active_counts.get(r.symbol, 0) + 1
        return today_counts, active_counts, recent_signals

    def process_candle_close(
        self,
        symbol: str,
        timeframe: str,
        candle_close_time: datetime,
    ) -> list[dict[str, Any]]:
        """Evaluate strategies at `candle_close_time`, rank & store new signals, and update open ones."""
        sym = symbol.upper()
        self.last_candle_processed_at = candle_close_time
        self.data_status = "LIVE"

        bar_min = interval_minutes(timeframe)
        entry_cutoff = parse_hhmm(self.settings.session.entry_cutoff)
        squareoff = parse_hhmm(self.settings.session.squareoff_time)

        df = self.store.get_candles(sym, timeframe, end=candle_close_time)
        if df.empty:
            self.data_status = "STALE"
            return []

        strategies = load_strategies(self.settings, only_enabled=True)
        candles_map = {timeframe: df}
        ctx = build_context_at(
            symbol=sym,
            timeframe=timeframe,
            candles_by_tf=candles_map,
            candle_close_time=candle_close_time,
            bar_minutes=bar_min,
            entry_cutoff=entry_cutoff,
            squareoff_time=squareoff,
        )

        # 1. Collect candidate signals from enabled strategies
        candidates: list[Signal] = []
        for strat in strategies.values():
            if timeframe not in strat.timeframes:
                continue
            sig = strat.on_candle_close(ctx)
            if sig is not None:
                candidates.append(sig)

        created_cards: list[dict[str, Any]] = []
        if candidates:
            day_start = datetime.combine(candle_close_time.date(), datetime.min.time())
            today_counts, active_counts, recent_signals = self._today_context(day_start)
            ranked = rank_and_filter_signals(
                candidates,
                existing_today_count_by_symbol=today_counts,
                active_count_by_symbol=active_counts,
                recent_signals=recent_signals,
                settings=self.settings,
                db_path=self.db_path,
            )
            for item in ranked:
                saved = self._persist_ranked_signal(item)
                if saved is not None:
                    created_cards.append(saved)
                    if saved.get("hidden_reason") is None:
                        self._emit({"type": "signal_created", "signal": saved})

        # 2. Update lifecycle of open & SHADOW signals for this symbol & timeframe
        self._advance_open_signals(sym, timeframe, candle_close_time, df, bar_min, squareoff)
        return created_cards

    def _persist_ranked_signal(self, item: RankedSignal) -> dict[str, Any] | None:
        sig = item.signal
        guide = suggest_option(
            symbol=sig.symbol,
            side=sig.side,
            index_entry=sig.entry_trigger,
            index_risk_pts=sig.risk_pts,
            provider=self.option_provider,
            settings=self.settings,
        )
        notes = sig.notes
        if item.confluence_notes:
            notes = f"{notes}; {item.confluence_notes}"

        initial_status = "SHADOW" if item.hidden_reason is not None else "WAITING_TRIGGER"

        with get_session(self.db_path) as session:
            row = SignalRow(
                strategy=sig.strategy,
                symbol=sig.symbol,
                timeframe=sig.timeframe,
                side=sig.side,
                signal_time=sig.signal_time,
                entry_trigger=sig.entry_trigger,
                entry_mode=sig.entry_mode,
                stop=sig.stop,
                target=round(sig.target_price, 2),
                rr_target=sig.rr_target,
                trail_json=json.dumps(sig.trail.to_dict()) if sig.trail else None,
                valid_until=sig.valid_until,
                max_slippage_pts=sig.max_slippage_pts,
                score=item.score,
                notes=notes,
                status=initial_status,
                hidden_reason=item.hidden_reason,
                option_guide_json=json.dumps(guide.to_dict()),
            )
            session.add(row)
            try:
                session.flush()
            except IntegrityError:
                session.rollback()
                return None

            session.add(
                SignalEventRow(
                    signal_id=row.id,
                    ts=sig.signal_time,
                    event="SHADOW" if initial_status == "SHADOW" else "NEW",
                    price=sig.entry_trigger,
                    note=notes,
                )
            )
            session.commit()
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
                "score": row.score,
                "notes": row.notes,
                "status": row.status,
                "hidden_reason": row.hidden_reason,
                "option_guide": guide.to_dict(),
                "oos_stats": {
                    "trades": item.oos_trades,
                    "win_rate": item.oos_win_rate,
                    "expectancy_R": item.oos_expectancy,
                },
            }

    def _advance_open_signals(
        self,
        symbol: str,
        timeframe: str,
        candle_close_time: datetime,
        candles_df: pd.DataFrame,
        bar_min: int,
        squareoff_time,
    ) -> None:
        costs = CostModel.from_settings(self.settings)
        with get_session(self.db_path) as session:
            open_rows = session.scalars(
                select(SignalRow).where(
                    SignalRow.symbol == symbol,
                    SignalRow.timeframe == timeframe,
                    SignalRow.status.in_(TRACKABLE_STATUSES),
                )
            ).all()

            for row in open_rows:
                is_shadow = row.hidden_reason is not None or row.status == "SHADOW"
                future = candles_df[
                    (pd.to_datetime(candles_df["datetime"]) >= row.signal_time)
                    & (
                        pd.to_datetime(candles_df["datetime"]) + timedelta(minutes=bar_min)
                        <= candle_close_time
                    )
                ]
                if future.empty:
                    if candle_close_time > row.valid_until and row.status in {"WAITING_TRIGGER", "SHADOW"}:
                        row.status = "EXPIRED"
                        session.add(
                            SignalEventRow(
                                signal_id=row.id,
                                ts=candle_close_time,
                                event="EXPIRED",
                                price=row.entry_trigger,
                                note="Not triggered before valid_until",
                            )
                        )
                    continue

                sig = Signal(
                    strategy=row.strategy,
                    symbol=row.symbol,
                    timeframe=row.timeframe,
                    side=row.side,  # type: ignore[arg-type]
                    signal_time=row.signal_time,
                    entry_trigger=row.entry_trigger,
                    entry_mode=row.entry_mode,  # type: ignore[arg-type]
                    stop=row.stop,
                    rr_target=row.rr_target,
                    trail=TrailRule.from_dict(json.loads(row.trail_json) if row.trail_json else None),
                    valid_until=row.valid_until,
                    max_slippage_pts=row.max_slippage_pts,
                    notes=row.notes,
                )

                trade = simulate_signal(
                    sig,
                    future,
                    costs=costs,
                    squareoff_time=squareoff_time,
                    bar_minutes=bar_min,
                )

                if trade is None:
                    if candle_close_time > row.valid_until:
                        row.status = "EXPIRED"
                        session.add(
                            SignalEventRow(
                                signal_id=row.id,
                                ts=candle_close_time,
                                event="EXPIRED",
                                price=row.entry_trigger,
                                note="Expired or skipped by slippage/risk filter",
                            )
                        )
                    continue

                latest_bar_close = (
                    pd.to_datetime(future["datetime"]).iloc[-1].to_pydatetime()
                    + timedelta(minutes=bar_min)
                )
                is_final_exit = (
                    trade.reason in {"SL", "TP", "TRAIL"}
                    or (
                        trade.reason == "EOD"
                        and latest_bar_close.time() >= squareoff_time
                    )
                )
                if is_final_exit:
                    new_status = REASON_TO_STATUS.get(trade.reason, "EOD_EXIT")
                    row.status = new_status
                    session.add(
                        SignalEventRow(
                            signal_id=row.id,
                            ts=trade.exit_time,
                            event=trade.reason,
                            price=trade.exit,
                            note=f"Paper exit ({trade.reason}) {trade.r_mult:+.2f}R",
                        )
                    )
                    existing_pt = session.scalar(
                        select(PaperTradeRow).where(PaperTradeRow.signal_id == row.id)
                    )
                    if existing_pt is None:
                        session.add(
                            PaperTradeRow(
                                signal_id=row.id,
                                entry_time=trade.entry_time,
                                entry=trade.entry,
                                exit_time=trade.exit_time,
                                exit=trade.exit,
                                reason=trade.reason,
                                r_mult=trade.r_mult,
                                net_pct=trade.net_pct,
                            )
                        )
                    if not is_shadow:
                        self._emit(
                            {
                                "type": "signal_resolved",
                                "signal_id": row.id,
                                "symbol": row.symbol,
                                "strategy": row.strategy,
                                "status": new_status,
                                "r_mult": trade.r_mult,
                                "reason": trade.reason,
                            }
                        )
                else:
                    if row.status == "WAITING_TRIGGER":
                        row.status = "ACTIVE"
                        session.add(
                            SignalEventRow(
                                signal_id=row.id,
                                ts=trade.entry_time,
                                event="TRIGGERED",
                                price=trade.entry,
                                note="Entry triggered",
                            )
                        )
                        self._emit(
                            {
                                "type": "signal_triggered",
                                "signal_id": row.id,
                                "symbol": row.symbol,
                                "entry": trade.entry,
                            }
                        )
                    elif row.status == "SHADOW":
                        has_trig = session.scalar(
                            select(SignalEventRow).where(
                                SignalEventRow.signal_id == row.id,
                                SignalEventRow.event == "TRIGGERED",
                            )
                        )
                        if has_trig is None:
                            session.add(
                                SignalEventRow(
                                    signal_id=row.id,
                                    ts=trade.entry_time,
                                    event="TRIGGERED",
                                    price=trade.entry,
                                    note="Shadow entry triggered",
                                )
                            )
            session.commit()
