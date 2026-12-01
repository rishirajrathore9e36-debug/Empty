"""Wires the database, event bus and safety kernel together."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from .config import Settings
from .db import init_db, make_engine, make_session_factory
from .events.bus import EventBus
from .safety.kernel import SafetyKernel
from .timeutil import utcnow


@dataclass
class Core:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker
    bus: EventBus
    kernel: SafetyKernel
    clock: Callable[[], datetime]

    def close(self) -> None:
        self.engine.dispose()


def build_core(settings: Settings, clock: Optional[Callable[[], datetime]] = None,
               approval_verifier: Optional[Callable[[str], bool]] = None) -> Core:
    clock = clock or utcnow
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    bus = EventBus(session_factory, clock=clock)
    kernel = SafetyKernel(settings, session_factory, bus, clock=clock, approval_verifier=approval_verifier)
    return Core(settings, engine, session_factory, bus, kernel, clock)
