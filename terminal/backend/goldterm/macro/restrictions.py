"""When news makes trading unsafe: a window around scheduled high-impact releases.

Pure. Three answers, and the third is the important one:

  clear       the calendar is current, covers the next `horizon_hours`, and no matching release is inside
              its window right now
  restricted  a matching release is inside its window: `before_minutes` ahead of it until `after_minutes` after it
  unknown     the calendar cannot be trusted: missing, unreadable, old, or it ends before the horizon

"No events listed" is not proof that nothing is scheduled, so `unknown` is never reported as `clear`.
Stage 9 (execution gating) must treat `unknown` the way it treats `restricted`: fail closed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, Tuple

from .types import IMPACTS, OK, CalendarData, CalendarEvent, MacroError, require_utc

CLEAR, RESTRICTED, UNKNOWN = "clear", "restricted", "unknown"


@dataclass(frozen=True)
class RestrictionConfig:
    before_minutes: int = 30
    after_minutes: int = 30
    impacts: Tuple[str, ...] = ("high",)
    categories: Tuple[str, ...] = ()      # empty: every category of the chosen impacts
    horizon_hours: int = 24               # the calendar must cover at least this far ahead

    def __post_init__(self) -> None:
        if not 0 <= self.before_minutes <= 720 or not 0 <= self.after_minutes <= 720:
            raise MacroError("news windows must be between 0 and 720 minutes")
        if not self.impacts or any(i not in IMPACTS for i in self.impacts):
            raise MacroError("impacts must be a non-empty list from: %s" % ", ".join(IMPACTS))
        if not 1 <= self.horizon_hours <= 168:
            raise MacroError("horizon_hours must be between 1 and 168")


@dataclass(frozen=True)
class Restriction:
    state: str
    reason: str
    checked_at: datetime
    before_minutes: int
    after_minutes: int
    impacts: Tuple[str, ...]
    active: Tuple[CalendarEvent, ...] = ()
    next_event: Optional[CalendarEvent] = None
    covers_until: Optional[datetime] = None
    restricted_until: Optional[datetime] = None   # when the window of the active events closes


def _matches(event: CalendarEvent, cfg: RestrictionConfig) -> bool:
    if event.impact not in cfg.impacts:
        return False
    return not cfg.categories or event.category in cfg.categories


def check_restriction(calendar: Optional[CalendarData], now: datetime,
                      cfg: Optional[RestrictionConfig] = None) -> Restriction:
    cfg = cfg or RestrictionConfig()
    now = require_utc(now, "now")

    def result(state, reason, **more):
        return Restriction(state, reason, now, cfg.before_minutes, cfg.after_minutes, cfg.impacts, **more)

    if calendar is None:
        return result(UNKNOWN, "No economic calendar is configured, so scheduled releases cannot be checked.")
    covers = calendar.covers_until
    before, after = timedelta(minutes=cfg.before_minutes), timedelta(minutes=cfg.after_minutes)
    matching = [e for e in calendar.events if _matches(e, cfg)]
    active = tuple(e for e in matching if e.release_time - before <= now <= e.release_time + after)
    upcoming = [e for e in matching if e.release_time > now]
    nxt = upcoming[0] if upcoming else None
    until = max((e.release_time + after for e in active), default=None)
    if active:
        # A release inside its window restricts trading whatever else is wrong with the calendar.
        return result(RESTRICTED, "%s is inside its window." % ", ".join(e.name for e in active),
                      active=active, next_event=nxt, covers_until=covers, restricted_until=until)
    if calendar.state != OK:
        return result(UNKNOWN, "The calendar is %s%s, so scheduled releases cannot be checked."
                      % (calendar.state, (": " + calendar.reason.rstrip(".")) if calendar.reason else ""),
                      next_event=nxt, covers_until=covers)
    if calendar.rejected:
        first = calendar.rejected[0]
        return result(UNKNOWN, "%d row%s of the calendar file could not be read (first: line %d), so a release "
                      "could be missing." % (len(calendar.rejected), "" if len(calendar.rejected) == 1 else "s", first[0]),
                      next_event=nxt, covers_until=covers)
    if covers is None or covers < now + timedelta(hours=cfg.horizon_hours):
        return result(UNKNOWN, "The calendar has no entries at or beyond %d hours from now, so a release inside "
                      "that time could be missing." % cfg.horizon_hours, next_event=nxt, covers_until=covers)
    return result(CLEAR, "No matching release is inside its window now.", next_event=nxt, covers_until=covers)
