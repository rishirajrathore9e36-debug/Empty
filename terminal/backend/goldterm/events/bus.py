"""The activity log: persisted events plus a wake-up signal for live subscribers.

Every event is a row with a monotonic sequence number. Subscribers are only *woken*; they read
the rows from the database themselves, so a reconnecting client that remembers its last sequence
number sees no gap and no duplicate, and a slow client cannot lose events or stall the writer.

An event is written in the same transaction as the state change it describes (stage), and
subscribers are woken after that transaction commits (dispatch).
"""
from __future__ import annotations

import asyncio
import math
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Callable, Dict, List, Mapping, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from ..db.models import Event
from ..timeutil import iso, utcnow

LEVELS = ("debug", "info", "warning", "error", "critical")
MAX_MESSAGE = 2000
_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
_SOURCE_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


def to_jsonable(value):
    """Convert to plain JSON types, refusing anything that would have to be guessed at."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite number in event data")
        return value
    if isinstance(value, datetime):
        return iso(value)
    if isinstance(value, Enum):
        return to_jsonable(value.value)
    if isinstance(value, Mapping):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("event data keys must be strings, got %r" % (key,))
            out[key] = to_jsonable(item)
        return out
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((to_jsonable(item) for item in value), key=str)
    raise TypeError("not allowed in event data: %s" % type(value).__name__)


@dataclass(frozen=True)
class EventRecord:
    seq: int
    ts: datetime
    source: str
    type: str
    level: str
    message: str
    data: dict

    def as_dict(self) -> dict:
        return {
            "seq": self.seq, "ts": iso(self.ts), "source": self.source, "type": self.type,
            "level": self.level, "message": self.message, "data": self.data,
        }

    @classmethod
    def from_row(cls, row: Event) -> "EventRecord":
        return cls(row.id, row.ts, row.source, row.type, row.level, row.message, row.data)


class Subscription:
    """Wake-up handle. Wait on .event, clear it, then read events after your cursor."""

    def __init__(self, bus: "EventBus", key: int, event: asyncio.Event) -> None:
        self._bus = bus
        self._key = key
        self.event = event

    def close(self) -> None:
        self._bus._unsubscribe(self._key)


class EventBus:
    def __init__(self, session_factory: sessionmaker, clock: Optional[Callable[[], datetime]] = None) -> None:
        self._sf = session_factory
        self._clock = clock or utcnow
        self._lock = threading.Lock()
        self._wakers: Dict[int, Tuple[asyncio.AbstractEventLoop, asyncio.Event]] = {}
        self._next_key = 0

    # ---- writing
    def stage(self, session: Session, source: str, type: str, message: str = "",
              level: str = "info", data: Optional[dict] = None) -> EventRecord:
        """Insert an event inside the caller's transaction. Call dispatch() after it commits."""
        if not _SOURCE_RE.match(source or ""):
            raise ValueError("bad event source %r" % (source,))
        if not _TYPE_RE.match(type or ""):
            raise ValueError("bad event type %r (use domain.action)" % (type,))
        if level not in LEVELS:
            raise ValueError("bad event level %r" % (level,))
        if not isinstance(message, str) or len(message) > MAX_MESSAGE:
            raise ValueError("event message must be text of at most %d characters" % MAX_MESSAGE)
        payload = to_jsonable(data or {})
        row = Event(ts=self._clock(), source=source, type=type, level=level, message=message, data=payload)
        session.add(row)
        session.flush()
        return EventRecord.from_row(row)

    def dispatch(self) -> None:
        """Wake every live subscriber. Safe to call from any thread."""
        with self._lock:
            targets = list(self._wakers.items())
        for key, (loop, waker) in targets:
            try:
                loop.call_soon_threadsafe(waker.set)
            except RuntimeError:  # that loop has closed
                self._unsubscribe(key)

    def publish(self, source: str, type: str, message: str = "", level: str = "info",
                data: Optional[dict] = None) -> EventRecord:
        with self._sf.begin() as session:
            record = self.stage(session, source, type, message, level, data)
        self.dispatch()
        return record

    # ---- reading
    def _query(self, since: Optional[int], limit: int, type_prefix: Optional[str], level: Optional[str]):
        stmt = select(Event)
        if since is not None:
            stmt = stmt.where(Event.id > since)
        if type_prefix:
            stmt = stmt.where(Event.type.startswith(type_prefix, autoescape=True))
        if level:
            stmt = stmt.where(Event.level == level)
        return stmt, limit

    def read_since(self, since: int, limit: int = 500, type_prefix: Optional[str] = None,
                   level: Optional[str] = None) -> List[EventRecord]:
        """Events with seq > since, oldest first."""
        stmt, limit = self._query(since, limit, type_prefix, level)
        with self._sf() as session:
            rows = session.scalars(stmt.order_by(Event.id.asc()).limit(limit)).all()
            return [EventRecord.from_row(r) for r in rows]

    def read_latest(self, limit: int = 200, type_prefix: Optional[str] = None,
                    level: Optional[str] = None) -> List[EventRecord]:
        """The newest events, returned oldest first."""
        stmt, limit = self._query(None, limit, type_prefix, level)
        with self._sf() as session:
            rows = session.scalars(stmt.order_by(Event.id.desc()).limit(limit)).all()
            return [EventRecord.from_row(r) for r in reversed(rows)]

    def last_seq(self) -> int:
        with self._sf() as session:
            return int(session.scalar(select(func.max(Event.id))) or 0)

    # ---- live wake-ups
    def subscribe(self) -> Subscription:
        """Call from inside the event loop that will wait on the subscription."""
        loop = asyncio.get_running_loop()
        waker = asyncio.Event()
        with self._lock:
            key = self._next_key
            self._next_key += 1
            self._wakers[key] = (loop, waker)
        return Subscription(self, key, waker)

    def _unsubscribe(self, key: int) -> None:
        with self._lock:
            self._wakers.pop(key, None)
