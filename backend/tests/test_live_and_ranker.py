"""Tests for LiveEngine replay parity, idempotency, SHADOW tracking, confluence, and option guide."""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from app.data.store import CandleStore
from app.db import SignalRow, get_session, init_db
from app.engine.backtest import run_strategy_backtest
from app.engine.live import LiveEngine
from app.engine.options import suggest_option
from app.engine.ranker import rank_and_filter_signals
from app.settings import get_settings
from app.strategies.base import Signal
from app.strategies.orb import ORBStrategy


def _make_breakout_day(day: datetime = datetime(2026, 12, 10, 9, 15)) -> pd.DataFrame:
    rows = []
    for i in range(75):
        ts = day + timedelta(minutes=5 * i)
        if i < 3:  # 09:15..09:25 opening range: 22000..22040
            o, h, l, c = 22010.0, 22040.0, 22000.0, 22020.0
        elif i == 3:  # 09:30 breakout candle
            o, h, l, c = 22025.0, 22060.0, 22020.0, 22055.0
        else:  # rallies to target
            o = 22055.0 + (i - 3) * 15.0
            h = o + 20.0
            l = o - 5.0
            c = o + 10.0
        rows.append({"datetime": ts, "open": o, "high": h, "low": l, "close": c, "volume": 1000})
    return pd.DataFrame(rows)


def test_live_replay_matches_backtest_and_is_idempotent(tmp_path):
    db_file = tmp_path / "test_live.db"
    init_db(db_file)
    cfg = get_settings()
    store = CandleStore(db_path=db_file, settings=cfg)
    df = _make_breakout_day(datetime(2026, 12, 10, 9, 15))
    store.upsert_candles("NIFTY", "5m", df)

    bt = run_strategy_backtest(ORBStrategy(), "NIFTY", "5m", df, settings=cfg, save_to_db=False)
    assert len(bt["trades"]) == 1

    engine = LiveEngine(settings=cfg, db_path=db_file)
    for row in df.itertuples(index=False):
        close_ts = row.datetime.to_pydatetime() + timedelta(minutes=5)
        engine.process_candle_close("NIFTY", "5m", close_ts)
        # Run a second time on the same candle to verify idempotency
        engine.process_candle_close("NIFTY", "5m", close_ts)

    with get_session(db_file) as session:
        sigs = session.query(SignalRow).filter(SignalRow.strategy == "orb").all()
        assert len(sigs) == 1
        assert sigs[0].status == "HIT_TARGET"
        assert sigs[0].paper_trade is not None
        assert round(sigs[0].paper_trade.r_mult, 2) == round(bt["trades"][0]["r_mult"], 2)


def test_suppressed_signals_get_shadow_status_and_track_outcome(tmp_path):
    db_file = tmp_path / "test_shadow.db"
    init_db(db_file)
    cfg = get_settings()
    store = CandleStore(db_path=db_file, settings=cfg)
    df = _make_breakout_day(datetime(2026, 12, 10, 9, 15))
    store.upsert_candles("NIFTY", "5m", df)

    # Pre-seed an active non-hidden card so the new ORB signal hits Active card cap -> SHADOW
    with get_session(db_file) as session:
        session.add(
            SignalRow(
                strategy="seed_strat",
                symbol="NIFTY",
                timeframe="15m",
                side="LONG",
                signal_time=datetime(2026, 12, 10, 9, 30),
                entry_trigger=22000.0,
                entry_mode="NEXT_OPEN",
                stop=21900.0,
                target=22200.0,
                rr_target=2.0,
                valid_until=datetime(2026, 12, 10, 10, 0),
                max_slippage_pts=25.0,
                score=80.0,
                notes="seed",
                status="ACTIVE",
                hidden_reason=None,
            )
        )
        session.commit()

    engine = LiveEngine(settings=cfg, db_path=db_file)
    # Process up to 09:40 (signal triggers at 09:35 bar, not yet at target 22165)
    for row in df.iloc[:6].itertuples(index=False):
        close_ts = row.datetime.to_pydatetime() + timedelta(minutes=5)
        engine.process_candle_close("NIFTY", "5m", close_ts)

    with get_session(db_file) as session:
        orb_sig = session.query(SignalRow).filter(SignalRow.strategy == "orb").one()
        assert orb_sig.hidden_reason == "Active card cap reached"
        assert orb_sig.status == "SHADOW"

    # Continue through rest of day -> SHADOW signal resolves and records PaperTradeRow
    for row in df.iloc[6:].itertuples(index=False):
        close_ts = row.datetime.to_pydatetime() + timedelta(minutes=5)
        engine.process_candle_close("NIFTY", "5m", close_ts)

    with get_session(db_file) as session:
        orb_sig = session.query(SignalRow).filter(SignalRow.strategy == "orb").one()
        assert orb_sig.status == "HIT_TARGET"
        assert orb_sig.paper_trade is not None
        assert orb_sig.paper_trade.r_mult > 0


def test_ranker_confluence_counts_same_strategy_across_5m_and_15m_as_one_vote(tmp_path):
    db_file = tmp_path / "test_ranker.db"
    init_db(db_file)
    t = datetime(2026, 12, 10, 10, 0)
    orb_5m = Signal("orb", "NIFTY", "5m", "LONG", t, 22050.0, "NEXT_OPEN", 22000.0, 2.0, None, t + timedelta(minutes=30), 25.0, "ORB 5m")
    orb_15m = Signal("orb", "NIFTY", "15m", "LONG", t, 22051.0, "NEXT_OPEN", 22000.0, 2.0, None, t + timedelta(minutes=30), 25.0, "ORB 15m")
    ema_5m = Signal("ema_pullback", "NIFTY", "5m", "LONG", t, 22052.0, "NEXT_OPEN", 22010.0, 2.0, None, t + timedelta(minutes=30), 25.0, "EMA")

    ranked = rank_and_filter_signals([ema_5m], {}, {}, recent_signals=[orb_5m, orb_15m], db_path=db_file)
    assert len(ranked) == 1
    # orb on 5m and 15m must count as 1 vote, not 2
    assert ranked[0].confluence_count == 1


def test_option_guide_without_master():
    guide = suggest_option("NIFTY", "LONG", 22100.0, 40.0, provider=None)
    assert guide.option_type == "CE"
    assert guide.is_approximate is True
