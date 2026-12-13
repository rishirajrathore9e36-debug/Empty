"""Builders for the macro tests. Every number in the tests is written out by hand, never produced by a feed."""
from datetime import datetime, timedelta, timezone

from goldterm.macro.catalog import BY_ID, SERIES
from goldterm.macro.providers.base import classify
from goldterm.macro.types import (OK, CalendarData, CalendarEvent, Observation, SeriesData, sort_events,
                                  unavailable)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def at(text):
    """'2026-12-10 13:30' as a UTC time."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


def ser(series_id, rows, now=NOW, state=None):
    """A series from [(date, value), ...] written oldest first. Freshness is judged like a provider would."""
    data = classify(series_id, BY_ID[series_id], [Observation(d, v) for d, v in rows], now, "test source", None)
    if state is not None and data.state != state:
        data = SeriesData(series_id, state, "forced by the test" if state != OK else None, data.observations, now,
                          "test source")
    return data


def moved(series_id, earlier, latest, earlier_day="2026-11-09", latest_day="2026-12-09"):
    """Two observations 30 days apart."""
    return ser(series_id, [(earlier_day, earlier), (latest_day, latest)])


def event(name="CPI m/m", category="cpi", when="2026-12-09 13:30", impact="high", actual=None, forecast=None,
          previous=None, unit="% m/m"):
    return CalendarEvent(name, category, at(when), impact, actual, forecast, previous, unit, "US")


def cal(events, state=OK, reason=None, rejected=(), stamp=NOW):
    return CalendarData(state, reason, "test calendar", stamp, sort_events(list(events)), tuple(rejected))


def all_unavailable(now=NOW):
    return {s.id: unavailable(s.id, "test: nothing configured", "", now) for s in SERIES}
