"""The broker's server clock versus UTC.

MT5's Python API reports tick and candle times as BROKER SERVER time written as if it were UTC.
For a server on UTC+2 that is two hours ahead of the truth. Nothing in the API says what the
offset is, so it is measured: for each new tick, (tick time) minus (the bridge computer's UTC
clock) is the offset minus the tick's age. The result is snapped to the nearest half hour, and only
adopted after several DISTINCT ticks agree. A repeated tick (market closed) never counts, and a
sample that is not close to a half-hour multiple is discarded rather than rounded.

Limits, stated plainly:
  * it trusts the bridge computer's clock (keep Windows time synchronised);
  * a feed consistently 28 to 32 minutes old would be misread as a different offset by half an
    hour. Real XAUUSD feeds are seconds old, and the freshness check reports old feeds;
  * the offset is learned, not looked up: whether the broker moves it in summer is observed when
    it happens (a change is published as an event and persisted).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Deque, Optional, Tuple

from .errors import OffsetUnknown

SNAP_SECONDS = 1800
SNAP_TOLERANCE_SECONDS = 120.0
MIN_OFFSET_SECONDS = -12 * 3600
MAX_OFFSET_SECONDS = 14 * 3600


def snap_offset(diff_seconds: float) -> Optional[int]:
    """The half-hour offset a raw difference stands for, or None when it is not close to one."""
    if not math.isfinite(diff_seconds):
        return None
    candidate = int(round(diff_seconds / SNAP_SECONDS)) * SNAP_SECONDS
    if abs(diff_seconds - candidate) > SNAP_TOLERANCE_SECONDS:
        return None
    if not MIN_OFFSET_SECONDS <= candidate <= MAX_OFFSET_SECONDS:
        return None
    return candidate


@dataclass(frozen=True)
class OffsetChange:
    previous: Optional[int]
    current: int
    valid_from_server: int  # server time (seconds) of the earliest tick of the confirming run


class ServerClock:
    def __init__(self, persisted_offset: Optional[int] = None, persisted_valid_from: Optional[int] = None,
                 window: int = 20, min_confirm: int = 3) -> None:
        if min_confirm < 2 or window < min_confirm:
            raise ValueError("min_confirm must be at least 2 and not larger than the window")
        self._persisted = persisted_offset
        self._persisted_valid_from = persisted_valid_from
        self._min_confirm = min_confirm
        self._samples: Deque[Tuple[int, int, int]] = deque(maxlen=window)  # (offset, server_s, bridge_ms)
        self._last_key: Optional[int] = None
        self._observed: Optional[int] = None
        self._valid_from: Optional[int] = persisted_valid_from if persisted_offset is not None else None
        self._last_confirm_ms: Optional[int] = None
        self.rejected_samples = 0

    # ---- reading
    @property
    def observed(self) -> Optional[int]:
        return self._observed

    @property
    def offset(self) -> Optional[int]:
        if self._observed is not None:
            return self._observed
        if self._persisted is not None:
            return self._persisted
        return self._samples[-1][0] if self._samples else None

    @property
    def source(self) -> str:
        if self._observed is not None:
            return "observed"
        if self._persisted is not None:
            return "persisted"
        return "provisional" if self._samples else "unknown"

    @property
    def valid_from_server(self) -> Optional[int]:
        return self._valid_from

    @property
    def last_confirm_ms(self) -> Optional[int]:
        return self._last_confirm_ms

    def confirm_age_seconds(self, bridge_ms: int) -> Optional[float]:
        """Seconds (bridge clock) since a live sample last agreed with the observed offset."""
        if self._observed is None or self._last_confirm_ms is None:
            return None
        return (bridge_ms - self._last_confirm_ms) / 1000.0

    def to_utc_epoch(self, server_seconds: float) -> float:
        offset = self.offset
        if offset is None:
            raise OffsetUnknown("the broker's server-time offset has not been measured yet "
                                "(it needs live ticks while the market is open)")
        return server_seconds - offset

    # ---- learning
    def observe(self, tick_server_ms: int, bridge_epoch_ms: int) -> Optional[OffsetChange]:
        """Feed one tick. Returns an OffsetChange when the observed offset is new or different."""
        if tick_server_ms == self._last_key:
            return None  # the same tick again: carries no new information
        self._last_key = tick_server_ms
        candidate = snap_offset(tick_server_ms / 1000.0 - bridge_epoch_ms / 1000.0)
        if candidate is None:
            self.rejected_samples += 1
            return None
        self._samples.append((candidate, tick_server_ms // 1000, bridge_epoch_ms))
        tail = list(self._samples)[-self._min_confirm:]
        if len(tail) < self._min_confirm or any(sample[0] != candidate for sample in tail):
            return None
        self._last_confirm_ms = bridge_epoch_ms
        if candidate == self._observed:
            return None
        previous = self._observed if self._observed is not None else self._persisted
        run_start = len(self._samples)
        while run_start > 0 and self._samples[run_start - 1][0] == candidate:
            run_start -= 1
        first = self._samples[run_start][1]
        self._observed = candidate
        if previous is None or previous != candidate:
            self._valid_from = first
            return OffsetChange(previous, candidate, first)
        self._valid_from = self._persisted_valid_from if self._persisted_valid_from is not None else first
        return None
