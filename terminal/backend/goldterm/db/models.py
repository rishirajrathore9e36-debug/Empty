"""Tables: the event log and persisted system state (Stage 2), candles (Stage 3)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy import event as sa_event
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UTCDateTime


class Event(Base):
    """One thing that really happened. Append-only: the ORM refuses updates and deletes."""

    __tablename__ = "events"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class SystemState(Base):
    """Small persisted records (mode, kill switch, arming). One JSON document per key."""

    __tablename__ = "system_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class Candle(Base):
    """One COMPLETED candle. server_time is the broker's own timestamp and identifies the bar;
    open_time is the same instant in UTC, derived with offset_seconds (kept on the row so a wrong
    offset can be found and repaired later). offset_basis says how much to trust that offset:
    "observed" (the bar is newer than the first live measurement of this offset) or "assumed"
    (older history, converted on the assumption that the broker's clock did not change)."""

    __tablename__ = "candles"
    __table_args__ = (UniqueConstraint("symbol", "timeframe", "server_time", name="uq_candle_server_time"),
                      Index("ix_candle_open_time", "symbol", "timeframe", "open_time"))

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(4), nullable=False)
    server_time: Mapped[int] = mapped_column(BigInteger, nullable=False)
    open_time: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    offset_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    offset_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    tick_volume: Mapped[int] = mapped_column(BigInteger, nullable=True)
    spread: Mapped[int] = mapped_column(Integer, nullable=True)
    real_volume: Mapped[int] = mapped_column(BigInteger, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


@sa_event.listens_for(Event, "before_update")
def _events_cannot_change(mapper, connection, target):
    raise RuntimeError("events are append-only: updates are refused")


@sa_event.listens_for(Event, "before_delete")
def _events_cannot_be_deleted(mapper, connection, target):
    raise RuntimeError("events are append-only: deletes are refused")
