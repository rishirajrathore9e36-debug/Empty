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
from .macro.bias import BiasConfig
from .macro.providers.base import NoCalendarProvider, NoSeriesProvider
from .macro.providers.calendar_file import CalendarFileProvider
from .macro.providers.fred import FredProvider
from .macro.restrictions import RestrictionConfig
from .macro.service import MacroService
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
    macro: MacroService

    def close(self) -> None:
        self.engine.dispose()


def build_macro(settings: Settings, bus: EventBus, clock: Callable[[], datetime],
                series_provider=None, calendar_provider=None) -> MacroService:
    """The macro providers come from the settings. The two provider arguments exist so tests can inject stand-ins."""
    if series_provider is None:
        series_provider = FredProvider(settings.fred_api_key) if settings.macro_provider == "fred" else NoSeriesProvider()
    if calendar_provider is None:
        calendar_provider = (CalendarFileProvider(str(settings.calendar_file), settings.calendar_max_age_days)
                             if settings.calendar_file else NoCalendarProvider())
    restriction = RestrictionConfig(settings.news_before_minutes, settings.news_after_minutes, settings.news_impacts,
                                    settings.news_categories, settings.news_horizon_hours)
    return MacroService(series_provider, calendar_provider, BiasConfig(), restriction, settings.macro_refresh_seconds,
                        clock, publish=lambda source, type_, message, level, data: bus.publish(source, type_, message, level, data))


def build_core(settings: Settings, clock: Optional[Callable[[], datetime]] = None,
               approval_verifier: Optional[Callable[[str], bool]] = None,
               market_client: Optional[BridgeClient] = None,
               macro_series_provider=None, macro_calendar_provider=None) -> Core:
    clock = clock or utcnow
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    bus = EventBus(session_factory, clock=clock)
    kernel = SafetyKernel(settings, session_factory, bus, clock=clock, approval_verifier=approval_verifier)
    # market_client exists so tests can inject a stand-in; production builds the real client from settings
    market = MarketDataService(settings, session_factory, bus, client=market_client, clock=clock)
    macro = build_macro(settings, bus, clock, macro_series_provider, macro_calendar_provider)
    return Core(settings, engine, session_factory, bus, kernel, clock, market, macro)
