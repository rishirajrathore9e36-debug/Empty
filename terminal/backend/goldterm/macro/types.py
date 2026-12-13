"""Plain data for the macro layer. Nothing here fetches, stores or invents a value.

A series or a calendar is always in one of three states, and the state travels with the data:
  ok           the provider answered and the newest value is recent enough
  stale        the provider answered but the newest value is older than it should be: shown, never voted on
  unavailable  there is no usable value: the reason says why, and there are no observations at all
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional, Tuple

OK, STALE, UNAVAILABLE = "ok", "stale", "unavailable"
STATES = (OK, STALE, UNAVAILABLE)

IMPACTS = ("high", "medium", "low", "unknown")
# What a calendar event can be about. Anything else is "other": it is shown, but it never moves the bias.
EVENT_CATEGORIES = ("fed_rate", "cpi", "core_cpi", "ppi", "nfp", "unemployment", "gdp", "other")


class MacroError(ValueError):
    """Data that does not fit the rules of this package. It is refused, not repaired."""


def is_finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def parse_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise MacroError("%r is not a date like 2026-12-10" % (text,)) from None


def require_utc(moment: datetime, what: str) -> datetime:
    if not isinstance(moment, datetime) or moment.tzinfo is None or moment.utcoffset() is None:
        raise MacroError("%s must carry a time zone" % what)
    return moment.astimezone(timezone.utc)


@dataclass(frozen=True)
class Observation:
    period: str    # the day the value is for, YYYY-MM-DD
    value: float

    def __post_init__(self) -> None:
        parse_date(self.period)
        if not is_finite(self.value):
            raise MacroError("an observation value must be a finite number")

    @property
    def day(self) -> date:
        return date.fromisoformat(self.period)


@dataclass(frozen=True)
class SeriesData:
    """One series as a provider reported it. Observations run oldest first, one per day."""

    series_id: str
    state: str
    reason: Optional[str] = None
    observations: Tuple[Observation, ...] = ()
    fetched_at: Optional[datetime] = None
    source: str = ""
    source_url: Optional[str] = None        # a link a person can open. Never contains a key
    skipped: int = 0                        # values the provider sent that were not numbers, and were dropped

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise MacroError("unknown state %r" % (self.state,))
        if self.state == UNAVAILABLE:
            if self.observations:
                raise MacroError("an unavailable series has no observations")
            if not self.reason:
                raise MacroError("an unavailable series must say why")
        elif not self.observations:
            raise MacroError("a series that is %s must have observations" % self.state)
        days = [o.day for o in self.observations]
        if any(b <= a for a, b in zip(days, days[1:])):
            raise MacroError("observations must be oldest first with one per day")

    @property
    def latest(self) -> Optional[Observation]:
        return self.observations[-1] if self.observations else None

    @property
    def usable(self) -> bool:
        """Only an ok series may take part in the bias."""
        return self.state == OK

    def days_before(self, days: int) -> Optional[Observation]:
        """The newest observation that is at least `days` calendar days older than the latest one."""
        if len(self.observations) < 2:
            return None
        cutoff = self.observations[-1].day - timedelta(days=days)
        for obs in reversed(self.observations[:-1]):
            if obs.day <= cutoff:
                return obs
        return None


def unavailable(series_id: str, reason: str, source: str = "", fetched_at: Optional[datetime] = None) -> SeriesData:
    return SeriesData(series_id, UNAVAILABLE, reason, (), fetched_at, source)


@dataclass(frozen=True)
class CalendarEvent:
    name: str
    category: str
    release_time: datetime        # UTC
    impact: str
    actual: Optional[float] = None
    forecast: Optional[float] = None
    previous: Optional[float] = None
    unit: Optional[str] = None
    country: str = ""

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise MacroError("an event needs a name")
        if self.category not in EVENT_CATEGORIES:
            raise MacroError("unknown event category %r" % (self.category,))
        if self.impact not in IMPACTS:
            raise MacroError("unknown impact %r" % (self.impact,))
        require_utc(self.release_time, "release_time")
        for label, value in (("actual", self.actual), ("forecast", self.forecast), ("previous", self.previous)):
            if value is not None and not is_finite(value):
                raise MacroError("%s must be a finite number or empty" % label)


@dataclass(frozen=True)
class CalendarData:
    state: str
    reason: Optional[str] = None
    source: str = ""
    data_timestamp: Optional[datetime] = None   # when the file was last written: how fresh the calendar is
    events: Tuple[CalendarEvent, ...] = ()      # oldest release first
    rejected: Tuple[Tuple[int, str], ...] = ()  # (line number, why) of rows that could not be read

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise MacroError("unknown state %r" % (self.state,))
        if self.state == UNAVAILABLE and (self.events or not self.reason):
            raise MacroError("an unavailable calendar has no events and says why")
        times = [e.release_time for e in self.events]
        if any(b < a for a, b in zip(times, times[1:])):
            raise MacroError("events must be ordered by release time")

    @property
    def covers_until(self) -> Optional[datetime]:
        """The release time of the last event in the file. The file says nothing about what comes after it."""
        return self.events[-1].release_time if self.events else None


def no_calendar(reason: str) -> CalendarData:
    return CalendarData(UNAVAILABLE, reason)


def sort_events(events: List[CalendarEvent]) -> Tuple[CalendarEvent, ...]:
    return tuple(sorted(events, key=lambda e: (e.release_time, e.name)))
