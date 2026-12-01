"""Tables created in Stage 2: the event log and the persisted system state."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, String, Text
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


@sa_event.listens_for(Event, "before_update")
def _events_cannot_change(mapper, connection, target):
    raise RuntimeError("events are append-only: updates are refused")


@sa_event.listens_for(Event, "before_delete")
def _events_cannot_be_deleted(mapper, connection, target):
    raise RuntimeError("events are append-only: deletes are refused")
