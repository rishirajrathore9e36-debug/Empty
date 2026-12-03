from sqlalchemy.engine import Engine

from .base import Base, UTCDateTime, make_engine, make_session_factory
from .models import Candle, Event, SystemState


def init_db(engine: Engine) -> None:
    """Create missing tables. Alembic migrations arrive before the first schema change on real data."""
    Base.metadata.create_all(engine)


__all__ = ["Base", "UTCDateTime", "make_engine", "make_session_factory", "Event", "SystemState", "Candle", "init_db"]
