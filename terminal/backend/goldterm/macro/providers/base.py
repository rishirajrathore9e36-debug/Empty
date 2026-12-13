"""What every provider promises, and the helpers they share."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, Optional, Sequence, Tuple

from ..catalog import SeriesSpec
from ..types import OK, STALE, CalendarData, Observation, SeriesData, no_calendar, unavailable


def redact(text: str, *secrets: Optional[str]) -> str:
    """Remove every secret from text that may be shown or logged."""
    out = str(text)
    for secret in secrets:
        if secret:
            out = out.replace(secret, "***")
    return out


def classify(series_id: str, spec: SeriesSpec, observations: Sequence[Observation], now: datetime, source: str,
             source_url: Optional[str], skipped: int = 0) -> SeriesData:
    """ok when the newest value is recent enough for this series, otherwise stale."""
    if not observations:
        return unavailable(series_id, "the provider returned no usable values", source, now)
    latest = observations[-1]
    age_days = (now.date() - latest.day).days
    if age_days > spec.max_age_days:
        return SeriesData(series_id, STALE, "the newest value is %d days old (more than %d days)" %
                          (age_days, spec.max_age_days), tuple(observations), now, source, source_url, skipped)
    return SeriesData(series_id, OK, None, tuple(observations), now, source, source_url, skipped)


class NoSeriesProvider:
    """Used when no macro provider is configured. Every series is unavailable and says so."""

    name = "none"
    source = ""
    notice = ""

    def fetch_all(self, specs: Sequence[SeriesSpec], now: datetime) -> Dict[str, SeriesData]:
        reason = "no macro data provider is configured (set GT_MACRO_PROVIDER)"
        return {s.id: unavailable(s.id, reason, "", now) for s in specs}


class NoCalendarProvider:
    name = "none"

    def load(self, now: datetime) -> CalendarData:
        return no_calendar("no calendar file is configured (set GT_CALENDAR_FILE)")


def timeout_delta(seconds: float) -> timedelta:
    return timedelta(seconds=seconds)
