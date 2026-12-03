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
from .marketdata.client import BridgeClient
from .marketdata.service import MarketDataService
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
    market: MarketDataService

    def close(self) -> None:
        self.engine.dispose()


def build_core(settings: Settings, clock: Optional[Callable[[], datetime]] = None,
               approval_verifier: Optional[Callable[[str], bool]] = None,
               market_client: Optional[BridgeClient] = None) -> Core:
    clock = clock or utcnow
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    bus = EventBus(session_factory, clock=clock)
    kernel = SafetyKernel(settings, session_factory, bus, clock=clock, approval_verifier=approval_verifier)
    # market_client exists so tests can inject a stand-in; production builds the real client from settings
    market = MarketDataService(settings, session_factory, bus, client=market_client, clock=clock)
    return Core(settings, engine, session_factory, bus, kernel, clock, market)
