"""Reads the economic calendar from a CSV file that the person supplies.

No calendar is built in and none is downloaded: release times, forecasts and impact levels are facts that
someone has to take from a real source (the official release calendars of BLS, BEA and the Federal Reserve,
or a calendar service they trust). This reader checks the file and reports exactly what it could not read.

Columns (header row required, any order, extra columns are ignored):
  release_time_utc   required  ISO 8601 with a zone, such as 2026-12-10T13:30:00Z or 2026-12-10T08:30:00-05:00
  name               required  what is released
  impact             required  high, medium or low
  category           optional  fed_rate, cpi, core_cpi, ppi, nfp, unemployment, gdp or other (empty means other)
  actual, forecast, previous   optional numbers (plain, no % sign or units)
  unit               optional  text such as "% m/m"
  country            optional  text such as US

A time without a zone is refused, not assumed: a wrong zone shifts a release by hours.
"""
from __future__ import annotations

import csv
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from ..types import (EVENT_CATEGORIES, OK, STALE, CalendarData, CalendarEvent, MacroError, is_finite, no_calendar,
                     sort_events)

MAX_BYTES = 2_000_000
MAX_ROWS = 20000
REQUIRED = ("release_time_utc", "name", "impact")
OPTIONAL = ("category", "actual", "forecast", "previous", "unit", "country")
FILE_IMPACTS = ("high", "medium", "low")


def parse_time(text: str) -> datetime:
    raw = (text or "").strip()
    if not raw:
        raise MacroError("release_time_utc is empty")
    candidate = raw[:-1] + "+00:00" if raw[-1:] in ("Z", "z") else raw
    try:
        moment = datetime.fromisoformat(candidate)
    except ValueError:
        raise MacroError("release_time_utc %r is not an ISO 8601 time like 2026-12-10T13:30:00Z" % raw[:40]) from None
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise MacroError("release_time_utc %r has no time zone: add Z for UTC or an offset like +05:30" % raw[:40])
    return moment.astimezone(timezone.utc)


def parse_number(text: Optional[str], column: str) -> Optional[float]:
    raw = (text or "").strip()
    if raw == "":
        return None
    try:
        value = float(raw)
    except ValueError:
        raise MacroError("%s %r is not a plain number (no %%, no units)" % (column, raw[:20])) from None
    if not is_finite(value):
        raise MacroError("%s %r is not a finite number" % (column, raw[:20]))
    return value


def parse_row(row: Dict[str, Optional[str]]) -> CalendarEvent:
    name = (row.get("name") or "").strip()
    if not name:
        raise MacroError("name is empty")
    impact = (row.get("impact") or "").strip().lower()
    if impact not in FILE_IMPACTS:
        raise MacroError("impact %r must be high, medium or low" % impact[:20])
    category = (row.get("category") or "").strip().lower() or "other"
    if category not in EVENT_CATEGORIES:
        raise MacroError("category %r must be one of: %s" % (category[:20], ", ".join(EVENT_CATEGORIES)))
    unit = (row.get("unit") or "").strip() or None
    return CalendarEvent(name=name, category=category, release_time=parse_time(row.get("release_time_utc") or ""),
                         impact=impact, actual=parse_number(row.get("actual"), "actual"),
                         forecast=parse_number(row.get("forecast"), "forecast"),
                         previous=parse_number(row.get("previous"), "previous"), unit=unit,
                         country=(row.get("country") or "").strip())


def parse_calendar_text(text: str) -> Tuple[List[CalendarEvent], List[Tuple[int, str]]]:
    """(events, rejected). A row that cannot be read is reported with its line number and left out."""
    reader = csv.DictReader(text.splitlines())
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise MacroError("the header row must contain: %s (missing: %s)" % (", ".join(REQUIRED), ", ".join(missing)))
    reader.fieldnames = header
    events: List[CalendarEvent] = []
    rejected: List[Tuple[int, str]] = []
    seen = set()
    for row in reader:
        line = reader.line_num
        if len(events) + len(rejected) >= MAX_ROWS:
            raise MacroError("the file has more than %d rows" % MAX_ROWS)
        if None in row:
            rejected.append((line, "the row has more values than the header has columns"))
            continue
        if not any((v or "").strip() for v in row.values()):
            continue            # a blank line
        try:
            event = parse_row(row)
        except MacroError as exc:
            rejected.append((line, str(exc)))
            continue
        key = (event.release_time, event.name.lower())
        if key in seen:
            rejected.append((line, "the same release time and name appear twice"))
            continue
        seen.add(key)
        events.append(event)
    return events, rejected


class CalendarFileProvider:
    name = "file"

    def __init__(self, path: str, max_age_days: float = 7.0) -> None:
        self._path = path
        self._max_age = timedelta(days=max_age_days)
        self._lock = threading.Lock()
        self._stamp: Optional[Tuple[int, int]] = None      # (mtime_ns, size) of what was parsed
        self._parsed: Optional[Tuple[List[CalendarEvent], List[Tuple[int, str]]]] = None

    @property
    def file_name(self) -> str:
        return os.path.basename(self._path)

    def load(self, now: datetime) -> CalendarData:
        source = "calendar file %s" % self.file_name
        try:
            info = os.stat(self._path)
        except FileNotFoundError:
            return no_calendar("the calendar file %s does not exist" % self.file_name)
        except OSError as exc:
            return no_calendar("the calendar file %s cannot be read (%s)" % (self.file_name, type(exc).__name__))
        if info.st_size > MAX_BYTES:
            return no_calendar("the calendar file is larger than %d MB" % (MAX_BYTES // 1_000_000))
        stamp = (info.st_mtime_ns, info.st_size)
        with self._lock:
            if stamp != self._stamp or self._parsed is None:
                try:
                    with open(self._path, "r", encoding="utf-8-sig", newline="") as handle:
                        text = handle.read(MAX_BYTES + 1)
                    self._parsed = parse_calendar_text(text)
                except (OSError, UnicodeDecodeError) as exc:
                    self._stamp = self._parsed = None
                    return no_calendar("the calendar file %s cannot be read (%s)" % (self.file_name, type(exc).__name__))
                except (MacroError, csv.Error) as exc:
                    self._stamp = self._parsed = None
                    return no_calendar("the calendar file %s is not usable: %s" % (self.file_name, exc))
                self._stamp = stamp
            events, rejected = self._parsed
        written = datetime.fromtimestamp(info.st_mtime, timezone.utc)
        if not events:
            reason = "the calendar file has no readable rows"
            if rejected:
                reason += " (%d rejected, first on line %d: %s)" % (len(rejected), rejected[0][0], rejected[0][1])
            return no_calendar(reason)
        age = now - written
        state, reason = OK, None
        if age > self._max_age:
            state = STALE
            reason = "the file was last written %d days ago (the limit is %g)" % (age.days, self._max_age.days)
        return CalendarData(state, reason, source, written, sort_events(events), tuple(rejected))
