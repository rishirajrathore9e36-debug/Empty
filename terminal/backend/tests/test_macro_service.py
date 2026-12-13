"""The macro service: lazy refresh, no stale-while-error, events only on real changes, no wall clock."""
import threading
import time
from datetime import timedelta

import pytest

from goldterm.macro.bias import BiasConfig
from goldterm.macro.catalog import SERIES
from goldterm.macro.providers.base import NoCalendarProvider, NoSeriesProvider
from goldterm.macro.restrictions import RestrictionConfig
from goldterm.macro.service import MacroService
from goldterm.macro.types import OK, STALE, UNAVAILABLE, Observation, SeriesData, unavailable
from helpers import FakeClock

from macro_helpers import cal, event


def good(now):
    """Every series current, with a change over 30 days."""
    out = {}
    for spec in SERIES:
        old, new = (now - timedelta(days=31)).date().isoformat(), (now - timedelta(days=1)).date().isoformat()
        out[spec.id] = SeriesData(spec.id, OK, None, (Observation(old, 2.0), Observation(new, 1.8)), now, "fake")
    return out


class FakeSeries:
    name = "fake"
    source = "fake source"
    notice = "fake notice"

    def __init__(self, behaviour="good"):
        self.behaviour = behaviour
        self.calls = 0
        self.delay = 0.0

    def fetch_all(self, specs, now):
        self.calls += 1
        time.sleep(self.delay)
        if self.behaviour == "raise":
            raise RuntimeError("secret detail that must not be shown")
        if self.behaviour == "bad":
            return {s.id: unavailable(s.id, "the provider is down", "fake", now) for s in specs}
        if self.behaviour == "partial":
            data = good(now)
            data["vix"] = unavailable("vix", "the provider has no VIX", "fake", now)
            return data
        if self.behaviour == "empty":
            return {}
        return good(now)


class FakeCalendar:
    name = "file"

    def __init__(self, data=None):
        self.data = data

    def load(self, now):
        return self.data


def build(provider=None, calendar=None, clock=None, published=None, refresh=900.0, retry=60.0):
    clock = clock or FakeClock()
    provider = provider or FakeSeries()
    log = [] if published is None else published
    service = MacroService(provider, calendar or NoCalendarProvider(), BiasConfig(), RestrictionConfig(), refresh,
                           clock, publish=lambda *args: log.append(args), retry_seconds=retry)
    return service, provider, clock, log


def test_the_first_call_fetches_and_later_calls_within_the_interval_do_not():
    service, provider, clock, _ = build()
    first = service.snapshot()
    clock.advance(899)
    assert service.snapshot() is first and provider.calls == 1
    clock.advance(1)
    assert service.snapshot() is not first and provider.calls == 2


def test_nothing_is_fetched_until_somebody_asks():
    service, provider, clock, _ = build()
    clock.advance(10_000)
    assert provider.calls == 0
    service.component()
    service.provider_name
    assert provider.calls == 0


def test_a_failed_fetch_is_retried_after_the_short_interval_not_the_long_one():
    service, provider, clock, _ = build(FakeSeries("bad"))
    service.snapshot()
    clock.advance(59)
    service.snapshot()
    assert provider.calls == 1
    clock.advance(1)
    service.snapshot()
    assert provider.calls == 2


def test_a_failed_refresh_shows_unavailable_not_the_previous_numbers():
    service, provider, clock, _ = build()
    assert service.snapshot().series["us10y"].state == OK
    provider.behaviour = "bad"
    clock.advance(900)
    after = service.snapshot()
    assert all(d.state == UNAVAILABLE and not d.observations for d in after.series.values())


def test_a_provider_that_raises_gives_unavailable_with_only_the_error_type():
    service, _, _, _ = build(FakeSeries("raise"))
    data = service.snapshot().series["us10y"]
    assert data.state == UNAVAILABLE and "RuntimeError" in data.reason and "secret detail" not in data.reason


def test_a_series_the_provider_forgot_is_unavailable():
    service, _, _, _ = build(FakeSeries("empty"))
    snap = service.snapshot()
    assert set(snap.series) == {s.id for s in SERIES}
    assert all(d.state == UNAVAILABLE and "did not report" in d.reason for d in snap.series.values())


def test_events_fire_on_real_changes_only():
    service, provider, clock, log = build(FakeSeries("bad"))
    service.snapshot()
    assert [e[1] for e in log] == ["macro.provider_unavailable"]
    for _ in range(3):
        clock.advance(61)
        service.snapshot()
    assert [e[1] for e in log] == ["macro.provider_unavailable"]
    provider.behaviour = "good"
    clock.advance(61)
    service.snapshot()
    assert [e[1] for e in log] == ["macro.provider_unavailable", "macro.provider_recovered"]
    clock.advance(901)
    service.snapshot()
    assert len(log) == 2
    event_data = log[0]
    assert event_data[0] == "macro" and event_data[3] == "warning" and event_data[4]["reasons"] == ["the provider is down"]


def test_a_first_successful_fetch_is_not_announced():
    service, _, _, log = build()
    service.snapshot()
    assert log == []


def test_no_provider_means_no_events_and_a_not_configured_component():
    service, _, clock, log = build(NoSeriesProvider())
    snap = service.snapshot()
    assert log == [] and not snap.any_data
    assert all("no macro data provider" in d.reason for d in snap.series.values())
    assert service.component()["status"] == "not_configured"


def test_the_health_component_reports_what_the_last_fetch_found_without_fetching():
    service, provider, clock, _ = build()
    assert service.component()["status"] == "unavailable" and provider.calls == 0
    service.snapshot()
    assert service.component()["status"] == "ok"
    provider.behaviour = "partial"
    clock.advance(900)
    service.snapshot()
    part = service.component()
    assert part["status"] == "delayed" and "11 of 12" in part["detail"]
    provider.behaviour = "bad"
    clock.advance(900)
    service.snapshot()
    assert service.component()["status"] == "unavailable" and "provider is down" in service.component()["detail"]


def test_two_callers_at_once_cause_one_fetch():
    service, provider, _, _ = build()
    provider.delay = 0.2
    results = []
    threads = [threading.Thread(target=lambda: results.append(service.snapshot())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert provider.calls == 1 and len({id(r) for r in results}) == 1


def test_the_restriction_event_fires_when_the_state_changes_and_when_the_first_state_is_restricted():
    clock = FakeClock()
    now = clock.now
    # a release in 20 minutes: inside the window
    calendar = FakeCalendar(cal([event(when=(now + timedelta(minutes=20)).strftime("%Y-%m-%d %H:%M")),
                                 event("later", "other", impact="low",
                                       when=(now + timedelta(days=3)).strftime("%Y-%m-%d %H:%M"))], stamp=now))
    service, _, _, log = build(calendar=calendar, clock=clock)
    assert service.restriction().state == "restricted"
    assert [e[1] for e in log] == ["macro.restriction_changed"] and log[0][4]["state"] == "restricted"
    service.restriction()
    assert len(log) == 1
    clock.advance(3600)                                  # the release is now 40 minutes old
    assert service.restriction().state == "clear"
    assert [e[4]["state"] for e in log] == ["restricted", "clear"]


def test_a_first_state_of_clear_or_unknown_is_not_announced():
    service, _, _, log = build()                         # no calendar: unknown
    assert service.restriction().state == "unknown" and log == []


def test_a_failing_publisher_never_breaks_the_service():
    clock = FakeClock()

    def boom(*args):
        raise RuntimeError("bus down")
    service = MacroService(FakeSeries("bad"), NoCalendarProvider(), BiasConfig(), RestrictionConfig(), 900, clock, boom)
    assert service.snapshot().any_data is False


def test_the_bias_uses_the_injected_clock_and_the_calendar_provider():
    clock = FakeClock()
    now = clock.now
    released = (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M")
    calendar = FakeCalendar(cal([event(when=released, actual=0.4, forecast=0.3)], stamp=now))
    service, _, _, _ = build(calendar=calendar, clock=clock)
    result = service.bias()
    assert {f.family: f.vote for f in result.families}["surprises"] == -1
    assert result.voting >= 2


def test_a_naive_clock_is_refused_by_the_rules():
    clock = FakeClock()
    service = MacroService(FakeSeries(), NoCalendarProvider(), BiasConfig(), RestrictionConfig(), 900,
                           lambda: clock.now.replace(tzinfo=None))
    with pytest.raises(Exception):
        service.bias()


def test_upcoming_follows_the_restriction_impacts():
    clock = FakeClock()
    now = clock.now
    calendar = FakeCalendar(cal([event("big", when=(now + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M")),
                                 event("small", impact="low", when=(now + timedelta(hours=6)).strftime("%Y-%m-%d %H:%M"))],
                                stamp=now))
    service, _, _, _ = build(calendar=calendar, clock=clock)
    assert [e.name for e in service.upcoming(72)] == ["big"]


def test_the_service_never_stores_anything(tmp_path, monkeypatch):
    """FRED's terms forbid storing its content. The service keeps one snapshot in memory and writes no file."""
    monkeypatch.chdir(tmp_path)
    service, _, _, _ = build()
    service.snapshot()
    service.bias()
    assert list(tmp_path.iterdir()) == []
