"""The one input type of the analysis package: a validated OHLC bar."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence


class AnalysisError(ValueError):
    """The input cannot be analysed (impossible or out-of-order data). It is refused, never repaired."""


def _finite(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise AnalysisError("%s is not a finite number: %r" % (name, value))
    return float(value)


@dataclass(frozen=True)
class Bar:
    """One completed candle. time is the open time in UTC epoch seconds. volume is the broker's tick
    volume (a count of price changes, not traded contracts), or None when none was supplied."""

    time: int
    open: float
    high: float
    low: float
    close: float
    volume: Optional[float] = None

    def __post_init__(self) -> None:
        if isinstance(self.time, bool) or not isinstance(self.time, int):
            raise AnalysisError("bar time must be a whole number of seconds: %r" % (self.time,))
        o, h, l, c = (_finite(n, getattr(self, n)) for n in ("open", "high", "low", "close"))
        if not (l <= o <= h and l <= c <= h):
            raise AnalysisError("impossible bar at %d: open or close outside low..high" % self.time)
        if self.volume is not None and (_finite("volume", self.volume) < 0):
            raise AnalysisError("negative volume at %d" % self.time)


def validate_series(bars: Sequence[Bar]) -> None:
    """Times must strictly increase. Gaps (weekends, closures) are normal and allowed."""
    for i in range(1, len(bars)):
        if bars[i].time <= bars[i - 1].time:
            raise AnalysisError("bars are not in strictly increasing time order at index %d" % i)


def bars_from_candles(rows: Sequence[Mapping[str, object]]) -> list:
    """Bars from the dicts that /api/market/candles returns (oldest first, UTC epoch seconds)."""
    bars = [Bar(int(r["time"]), r["open"], r["high"], r["low"], r["close"], r.get("tick_volume"))
            for r in rows]
    validate_series(bars)
    return bars
