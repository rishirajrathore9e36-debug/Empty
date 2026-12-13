"""build_core picks the providers and the news window from the settings."""
from dataclasses import replace
from datetime import timedelta

from goldterm.core import build_core
from goldterm.macro.providers.base import NoCalendarProvider, NoSeriesProvider
from goldterm.macro.providers.calendar_file import CalendarFileProvider
from goldterm.macro.providers.fred import FredProvider

KEY = "abcdef0123456789abcdef0123456789"


def test_the_default_core_has_no_provider_and_no_calendar(settings, clock):
    core = build_core(settings, clock=clock)
    try:
        assert isinstance(core.macro._series_provider, NoSeriesProvider)
        assert isinstance(core.macro._calendar_provider, NoCalendarProvider)
        assert (core.macro.provider_name, core.macro.calendar_name) == ("none", "none")
    finally:
        core.close()


def test_the_settings_choose_fred_and_the_calendar_file_and_the_window(settings, clock, tmp_path):
    configured = replace(settings, macro_provider="fred", fred_api_key=KEY, calendar_file=tmp_path / "calendar.csv",
                         calendar_max_age_days=3.0, macro_refresh_seconds=120.0, news_before_minutes=45,
                         news_after_minutes=15, news_impacts=("high", "medium"), news_categories=("cpi",),
                         news_horizon_hours=48)
    core = build_core(configured, clock=clock)
    try:
        macro = core.macro
        assert isinstance(macro._series_provider, FredProvider) and macro.provider_name == "fred"
        assert isinstance(macro._calendar_provider, CalendarFileProvider) and macro.calendar_name == "file"
        assert macro._calendar_provider._max_age == timedelta(days=3)
        assert macro.refresh_seconds == 120.0
        r = macro.restriction_config
        assert (r.before_minutes, r.after_minutes, r.impacts, r.categories, r.horizon_hours) == \
            (45, 15, ("high", "medium"), ("cpi",), 48)
    finally:
        core.close()


def test_the_macro_service_publishes_to_the_real_event_log(settings, clock):
    core = build_core(replace(settings, macro_provider="fred", fred_api_key=KEY), clock=clock)
    try:
        core.macro._series_provider = type("Down", (), {"name": "fred", "fetch_all": lambda self, specs, now: {}})()
        core.macro.snapshot()
        types = [e.type for e in core.bus.read_since(0, type_prefix="macro.")]
        assert types == ["macro.provider_unavailable"]
    finally:
        core.close()
