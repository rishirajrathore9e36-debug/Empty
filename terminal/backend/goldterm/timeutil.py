"""UTC helpers. Every timestamp in the system is timezone-aware UTC."""
from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    """ISO-8601 with a trailing Z. Refuses naive datetimes."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime refused: use timezone-aware UTC")
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso(text: str) -> datetime:
    """Inverse of iso(). Refuses timestamps without an offset."""
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("naive timestamp refused: %r" % (text,))
    return dt.astimezone(timezone.utc)
