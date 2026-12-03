"""Learning the broker's clock offset from ticks, and classifying tick freshness."""
import math

import pytest

from goldterm.marketdata.errors import OffsetUnknown
from goldterm.marketdata.freshness import CLOCK_ERROR, DELAYED, FRESH, STALE, UNKNOWN, classify
from goldterm.marketdata.servertime import ServerClock, snap_offset

NOW_MS = 1_796_198_400_000  # the bridge computer's UTC clock, in ms


def tick(offset_s, age_s=0.4, at_ms=NOW_MS):
    """(tick server time in ms, bridge clock in ms) for a tick of the given age on a broker at `offset_s`."""
    return int(at_ms + offset_s * 1000 - age_s * 1000), at_ms


def feed(clock, offset_s, n, start_ms=NOW_MS, age_s=0.4, step_ms=1000):
    last = None
    for i in range(n):
        t, now = tick(offset_s, age_s, start_ms + i * step_ms)
        last = clock.observe(t, now) or last
    return last


# ------------------------------------------------------------------ snapping
@pytest.mark.parametrize("diff,expected", [
    (7200, 7200), (7199.6, 7200), (7200 - 90, 7200), (7200 + 90, 7200), (10800, 10800), (0, 0), (-18000, -18000),
    (19800, 19800), (3600 * 14, 50400), (-3600 * 12, -43200)])
def test_snap_accepts_values_near_a_half_hour(diff, expected):
    assert snap_offset(diff) == expected


@pytest.mark.parametrize("diff", [7200 - 300, 7200 + 600, 900, 5400 - 900 + 1, 3600 * 15, -3600 * 13, 3600 * 40,
                                  float("nan"), math.inf, -math.inf])
def test_snap_refuses_values_that_are_not_close_to_one(diff):
    assert snap_offset(diff) is None


# ------------------------------------------------------------------ confirmation
def test_nothing_is_known_at_first():
    c = ServerClock()
    assert (c.offset, c.source, c.observed) == (None, "unknown", None)
    with pytest.raises(OffsetUnknown):
        c.to_utc_epoch(1_796_205_600)


def test_one_or_two_ticks_are_only_provisional_three_confirm():
    c = ServerClock()
    assert feed(c, 7200, 1) is None and (c.offset, c.source) == (7200, "provisional")
    assert feed(c, 7200, 1, start_ms=NOW_MS + 1000) is None and c.source == "provisional" and c.observed is None
    change = feed(c, 7200, 1, start_ms=NOW_MS + 2000)
    assert change is not None and (change.previous, change.current) == (None, 7200)
    assert c.source == "observed" and c.observed == 7200
    assert c.to_utc_epoch(1_796_205_600) == 1_796_198_400


def test_the_same_tick_repeated_never_confirms_anything():
    c = ServerClock()
    t, now = tick(7200)
    for i in range(50):  # the market is closed: the same last tick, again and again
        assert c.observe(t, now + i * 1000) is None
    assert c.source == "provisional" and c.observed is None


def test_a_stale_tick_is_discarded_not_rounded_to_a_wrong_offset():
    c = ServerClock()
    t, now = tick(7200, age_s=2400)  # a 40 minute old tick would look like +1.33 h
    assert c.observe(t, now) is None
    assert c.rejected_samples == 1 and c.source == "unknown"


def test_ticks_that_disagree_never_confirm():
    c = ServerClock()
    for i in range(12):  # alternating readings: a broken or flapping feed
        t, now = tick(7200 if i % 2 else 10800, 0.4, NOW_MS + i * 1000)
        assert c.observe(t, now) is None
    assert c.observed is None


def test_one_odd_sample_does_not_disturb_a_confirmed_offset():
    c = ServerClock()
    feed(c, 7200, 3)
    t, now = tick(10800, 0.4, NOW_MS + 10_000)
    assert c.observe(t, now) is None and c.observed == 7200
    assert feed(c, 7200, 3, start_ms=NOW_MS + 11_000) is None and c.observed == 7200


def test_a_real_change_needs_three_distinct_ticks_and_reports_when_it_began():
    c = ServerClock()
    feed(c, 7200, 3)
    assert feed(c, 10800, 2, start_ms=NOW_MS + 100_000) is None and c.observed == 7200
    change = feed(c, 10800, 1, start_ms=NOW_MS + 102_000)
    assert (change.previous, change.current) == (7200, 10800)
    first_server_s = (NOW_MS + 100_000) // 1000 + 10800  # the earliest tick of the confirming run
    assert abs(change.valid_from_server - first_server_s) <= 1 and c.valid_from_server == change.valid_from_server
    assert c.observed == 10800


def test_a_persisted_offset_is_used_until_live_ticks_say_otherwise():
    c = ServerClock(persisted_offset=7200, persisted_valid_from=1_796_000_000)
    assert (c.offset, c.source, c.observed) == (7200, "persisted", None)
    assert c.to_utc_epoch(1_796_205_600) == 1_796_198_400
    assert feed(c, 7200, 3) is None  # confirms what was stored: nothing to announce or persist again
    assert (c.source, c.valid_from_server) == ("observed", 1_796_000_000)  # still valid since the stored moment


def test_a_live_offset_that_contradicts_the_persisted_one_is_a_change():
    c = ServerClock(persisted_offset=7200, persisted_valid_from=1_796_000_000)
    change = feed(c, 10800, 3)
    assert (change.previous, change.current) == (7200, 10800)
    assert c.valid_from_server > 1_796_000_000


def test_confirmation_age_follows_the_bridge_clock():
    c = ServerClock()
    assert c.confirm_age_seconds(NOW_MS) is None
    feed(c, 7200, 3)
    assert c.confirm_age_seconds(NOW_MS + 2000) == 0.0
    assert c.confirm_age_seconds(NOW_MS + 62_000) == 60.0


def test_settings_that_make_confirmation_meaningless_are_refused():
    with pytest.raises(ValueError):
        ServerClock(min_confirm=1)
    with pytest.raises(ValueError):
        ServerClock(window=2, min_confirm=3)


# ------------------------------------------------------------------ freshness
@pytest.mark.parametrize("age,expected", [
    (0, FRESH), (0.4, FRESH), (10, FRESH), (10.01, DELAYED), (60, DELAYED), (60.01, STALE), (86400, STALE),
    (-1, FRESH), (-5, FRESH), (-5.01, CLOCK_ERROR), (-3600, CLOCK_ERROR),
    (None, UNKNOWN), (float("nan"), UNKNOWN), (math.inf, UNKNOWN)])
def test_classify_boundaries(age, expected):
    assert classify(age, 10, 60) == expected
