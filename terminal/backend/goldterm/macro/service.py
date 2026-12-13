"""Holds the macro data for the dashboard and, later, for execution gating.

It fetches lazily: nothing runs in the background, and a call that finds the data older than the refresh
interval fetches again before it answers. So data is never served past its interval, and a failed fetch
shows as "unavailable" rather than as the previous numbers (the brief says an unavailable provider is shown as
unavailable). FRED's terms forbid storing or caching its content: this object keeps the latest reply in
memory for one refresh interval and writes nothing to the database or to disk.

The service imports no other goldterm package. The event bus is passed in as a plain function.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Dict, Mapping, Optional

from .bias import BiasConfig, MacroBias, compute_bias, upcoming_events
from .catalog import SERIES
from .restrictions import RestrictionConfig, Restriction, RESTRICTED, check_restriction
from .types import OK, STALE, CalendarData, SeriesData, unavailable

log = logging.getLogger("goldterm.macro")
SOURCE = "macro"

Publish = Callable[[str, str, str, str, dict], None]   # (source, type, message, level, data)


@dataclass(frozen=True)
class Snapshot:
    series: Mapping[str, SeriesData]
    attempted_at: datetime
    any_data: bool


class MacroService:
    def __init__(self, series_provider, calendar_provider, bias_config: BiasConfig,
                 restriction_config: RestrictionConfig, refresh_seconds: float, clock: Callable[[], datetime],
                 publish: Optional[Publish] = None, retry_seconds: float = 60.0) -> None:
        self._series_provider = series_provider
        self._calendar_provider = calendar_provider
        self.bias_config = bias_config
        self.restriction_config = restriction_config
        self.refresh_seconds = refresh_seconds
        self.retry_seconds = retry_seconds
        self._clock = clock
        self._publish = publish
        self._fetch_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._snapshot: Optional[Snapshot] = None
        self._provider_ok: Optional[bool] = None
        self._restriction_state: Optional[str] = None

    # ------------------------------------------------------------------ info
    @property
    def provider_name(self) -> str:
        return self._series_provider.name

    @property
    def calendar_name(self) -> str:
        return self._calendar_provider.name

    @property
    def notice(self) -> str:
        return getattr(self._series_provider, "notice", "")

    @property
    def source(self) -> str:
        return getattr(self._series_provider, "source", "")

    # ------------------------------------------------------------------ plumbing
    def _emit(self, type_: str, message: str, level: str, data: dict) -> None:
        if self._publish is None:
            return
        try:
            self._publish(SOURCE, type_, message, level, data)
        except Exception:
            log.exception("could not publish %s", type_)

    def _due(self, snap: Optional[Snapshot], now: datetime) -> bool:
        if snap is None:
            return True
        wait = self.refresh_seconds if snap.any_data else min(self.refresh_seconds, self.retry_seconds)
        return now - snap.attempted_at >= timedelta(seconds=wait)

    def component(self) -> dict:
        """The health entry. It never fetches: it only reports what the last fetch found."""
        if self.provider_name == "none":
            return {"status": "not_configured", "detail": "No macro data provider is configured (GT_MACRO_PROVIDER)."}
        with self._state_lock:
            snap = self._snapshot
        if snap is None:
            return {"status": "unavailable", "detail": "Macro data has not been fetched yet."}
        total = len(snap.series)
        ok = sum(1 for d in snap.series.values() if d.state == OK)
        if ok == total:
            return {"status": "ok", "detail": "%d of %d series are current." % (ok, total)}
        if snap.any_data:
            return {"status": "delayed", "detail": "%d of %d series are current; the rest are stale or unavailable." % (ok, total)}
        reasons = sorted({d.reason for d in snap.series.values() if d.reason})
        return {"status": "unavailable", "detail": (reasons[0] if reasons else "No series could be read.")[:200]}

    # ------------------------------------------------------------------ series
    def snapshot(self) -> Snapshot:
        now = self._clock()
        with self._state_lock:
            snap = self._snapshot
        if not self._due(snap, now):
            return snap
        with self._fetch_lock:
            now = self._clock()
            with self._state_lock:
                snap = self._snapshot
            if not self._due(snap, now):       # another caller refreshed while this one waited
                return snap
            try:
                fetched = dict(self._series_provider.fetch_all(SERIES, now))
            except Exception as exc:
                log.exception("macro provider failed")
                fetched = {s.id: unavailable(s.id, "the provider failed unexpectedly (%s)" % type(exc).__name__,
                                             self._series_provider.name, now) for s in SERIES}
            for spec in SERIES:
                fetched.setdefault(spec.id, unavailable(spec.id, "the provider did not report it", "", now))
            snap = Snapshot(fetched, now, any(d.state in (OK, STALE) for d in fetched.values()))
            with self._state_lock:
                self._snapshot = snap
            self._note_provider(snap)
            return snap

    def _note_provider(self, snap: Snapshot) -> None:
        if self.provider_name == "none":
            return
        with self._state_lock:
            before, self._provider_ok = self._provider_ok, snap.any_data
        if before is snap.any_data:
            return
        if snap.any_data:
            if before is not None:
                self._emit("macro.provider_recovered", "Macro data is available again", "info",
                           {"provider": self.provider_name})
        else:
            reasons = sorted({d.reason for d in snap.series.values() if d.reason})[:3]
            self._emit("macro.provider_unavailable", "Macro data is unavailable", "warning",
                       {"provider": self.provider_name, "reasons": reasons})

    # ------------------------------------------------------------------ calendar, bias, restriction
    def calendar(self) -> CalendarData:
        return self._calendar_provider.load(self._clock())

    def bias(self) -> MacroBias:
        snap = self.snapshot()
        return compute_bias(snap.series, self.calendar(), self._clock(), self.bias_config)

    def restriction(self) -> Restriction:
        result = check_restriction(self.calendar(), self._clock(), self.restriction_config)
        with self._state_lock:
            before, self._restriction_state = self._restriction_state, result.state
        if (before is not None and before != result.state) or (before is None and result.state == RESTRICTED):
            level = "warning" if result.state != "clear" else "info"
            self._emit("macro.restriction_changed", "News restriction is now %s" % result.state, level,
                       {"state": result.state, "reason": result.reason,
                        "events": [e.name for e in result.active]})
        return result

    def upcoming(self, hours: int = 72):
        return upcoming_events(self.calendar(), self._clock(), hours, self.restriction_config.impacts)
