"""Previous day and previous week high and low, taken from the broker's own daily candles.

The broker's day does not start at 00:00 UTC (for a server on UTC+2 it starts at 22:00 UTC the day
before), and the offset can change with daylight saving. So the day a daily candle belongs to is read
from the candle's own open time: the nearest midnight of the broker's clock. Weeks run Monday to Sunday
on that same clock (so at a weekend the week that just ended is the current week, and "previous week"
is the one before it). Only daily candles that were complete at `as_of` are used.

Known limit: the broker day of `as_of` itself is read with the offset of the newest complete daily
candle, because no other offset is available here. For the first trading day after the broker moves its
clock that offset is out of date, so within an hour of server midnight on that day the day can be read
one day early or late (days_back off by one) and, in the first hour after the weekly open that follows a
change that moved the clock forward, the week can be read one week early. The previous day and week
levels are right at every other time. Documented in terminal/docs/indicators.md and pinned by a test."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from .bars import Bar, validate_series

DAY = 86400


@dataclass(frozen=True)
class PriorLevels:
    pdh: Optional[float] = None
    pdl: Optional[float] = None
    pwh: Optional[float] = None
    pwl: Optional[float] = None
    day_open: Optional[int] = None      # open time (UTC) of the daily candle the day levels come from
    days_back: Optional[int] = None     # broker days from that candle to as_of: 1 on a normal weekday, 3 on a Monday
    week_bars: int = 0                  # how many daily candles the week levels are built from (5 in a full week)
    week_open: Optional[int] = None     # open time (UTC) of the first of those candles, so the week used can be checked

    def as_dict(self) -> dict:
        return {"previous_day_high": self.pdh, "previous_day_low": self.pdl, "previous_week_high": self.pwh,
                "previous_week_low": self.pwl, "day_candle_open": self.day_open, "days_back": self.days_back,
                "week_candles": self.week_bars, "week_first_candle_open": self.week_open}


def _shift(open_time: int) -> int:
    """Seconds that move a daily candle's UTC open time onto the nearest midnight of the broker's clock."""
    return ((-(open_time % DAY) + DAY // 2) % DAY) - DAY // 2


def _day_id(open_time: int) -> int:
    return (open_time + _shift(open_time)) // DAY


def _week_id(day_id: int) -> int:
    return (day_id + 3) // 7        # day 0 of the epoch was a Thursday, so day 4 starts a Monday week


def prior_levels(daily: Sequence[Bar], as_of: int) -> PriorLevels:
    """Levels as known at `as_of` (UTC epoch seconds). A daily candle counts only once a nominal day
    has passed since it opened. With no complete candle, every level is None."""
    validate_series(daily)
    done = [b for b in daily if b.time + DAY <= as_of]
    if not done:
        return PriorLevels()
    previous = done[-1]     # complete, so a nominal day or more older than as_of: always an earlier broker day
    current = (as_of + _shift(previous.time)) // DAY
    week = _week_id(current) - 1
    members = [b for b in done if _week_id(_day_id(b.time)) == week]
    return PriorLevels(previous.high, previous.low,
                       max(b.high for b in members) if members else None,
                       min(b.low for b in members) if members else None,
                       previous.time, current - _day_id(previous.time), len(members),
                       members[0].time if members else None)
