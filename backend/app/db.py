"""SQLAlchemy database engine and ORM models for SetupScout."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterator

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from .settings import get_settings


class Base(DeclarativeBase):
    pass


class CandleRow(Base):
    __tablename__ = "candles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    o: Mapped[float] = mapped_column(Float, nullable=False)
    h: Mapped[float] = mapped_column(Float, nullable=False)
    l: Mapped[float] = mapped_column(Float, nullable=False)
    c: Mapped[float] = mapped_column(Float, nullable=False)
    v: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    __table_args__ = (
        UniqueConstraint("symbol", "interval", "ts", name="uq_candle_sym_int_ts"),
        Index("ix_candle_sym_int_ts", "symbol", "interval", "ts"),
    )


class SignalRow(Base):
    __tablename__ = "signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)  # LONG | SHORT
    signal_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    entry_trigger: Mapped[float] = mapped_column(Float, nullable=False)
    entry_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="NEXT_OPEN")
    stop: Mapped[float] = mapped_column(Float, nullable=False)
    target: Mapped[float] = mapped_column(Float, nullable=False)
    rr_target: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    trail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    valid_until: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    max_slippage_pts: Mapped[float] = mapped_column(Float, nullable=False, default=25.0)
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="NEW")
    hidden_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    option_guide_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    events: Mapped[list["SignalEventRow"]] = relationship(
        back_populates="signal", cascade="all, delete-orphan"
    )
    paper_trade: Mapped["PaperTradeRow | None"] = relationship(
        back_populates="signal", uselist=False, cascade="all, delete-orphan"
    )
    manual_trade: Mapped["ManualTradeRow | None"] = relationship(
        back_populates="signal", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint(
            "strategy", "symbol", "timeframe", "signal_time", name="uq_signal_strat_sym_tf_ts"
        ),
        Index("ix_signal_sym_ts", "symbol", "signal_time"),
    )


class SignalEventRow(Base):
    __tablename__ = "signal_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id"), nullable=False, index=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    event: Mapped[str] = mapped_column(String(24), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    signal: Mapped["SignalRow"] = relationship(back_populates="events")


class PaperTradeRow(Base):
    __tablename__ = "paper_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id"), nullable=False, unique=True, index=True
    )
    entry_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    entry: Mapped[float] = mapped_column(Float, nullable=False)
    exit_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    exit: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False)  # SL | TP | TRAIL | EOD
    r_mult: Mapped[float] = mapped_column(Float, nullable=False)
    net_pct: Mapped[float] = mapped_column(Float, nullable=False)

    signal: Mapped["SignalRow"] = relationship(back_populates="paper_trade")


class ManualTradeRow(Base):
    __tablename__ = "manual_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id"), nullable=False, unique=True, index=True
    )
    taken: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    user_entry: Mapped[float | None] = mapped_column(Float, nullable=True)
    user_exit: Mapped[float | None] = mapped_column(Float, nullable=True)
    user_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)

    signal: Mapped["SignalRow"] = relationship(back_populates="manual_trade")


class BacktestRunRow(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, default="5m")
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    start_ts: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_ts: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    costs_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    in_sample_stats: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    oos_stats: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    all_stats: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)


class ConfigSnapshotRow(Base):
    __tablename__ = "config_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)


class ResearchLogRow(Base):
    __tablename__ = "research_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    strategy: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    periods_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    vault_opened: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


_engines: dict[str, tuple[object, sessionmaker]] = {}


def get_engine_and_sessionmaker(db_path: Path | str | None = None):
    if db_path is None:
        settings = get_settings()
        resolved = settings.resolve_path(settings.app.db_path)
    else:
        resolved = Path(db_path)
    if str(resolved) != ":memory:":
        resolved.parent.mkdir(parents=True, exist_ok=True)
    key = str(resolved)
    if key not in _engines:
        url = "sqlite:///:memory:" if key == ":memory:" else f"sqlite:///{resolved.as_posix()}"
        engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
        Base.metadata.create_all(engine)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
        _engines[key] = (engine, SessionLocal)
    return _engines[key]


def init_db(db_path: Path | str | None = None) -> None:
    get_engine_and_sessionmaker(db_path)


def get_session(db_path: Path | str | None = None) -> Session:
    _, SessionLocal = get_engine_and_sessionmaker(db_path)
    return SessionLocal()


def get_db_dep() -> Iterator[Session]:
    db = get_session()
    try:
        yield db
    finally:
        db.close()
