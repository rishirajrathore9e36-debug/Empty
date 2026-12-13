"""The news window. The rule that matters most: a calendar that cannot be trusted is "unknown", never "clear"."""
import pytest

from goldterm.macro.restrictions import CLEAR, RESTRICTED, UNKNOWN, RestrictionConfig, check_restriction
from goldterm.macro.types import STALE, MacroError, no_calendar

from macro_helpers import NOW, at, cal, event

FAR = event("far ahead", "other", when="2026-12-12 12:00", impact="low")    # exactly 48 h ahead: covers the 24 h horizon


def check(events, cfg=None, **kw):
    return check_restriction(cal(list(events) + [FAR], **kw), NOW, cfg)


def test_no_calendar_is_unknown():
    result = check_restriction(None, NOW)
    assert result.state == UNKNOWN and "No economic calendar" in result.reason


def test_an_unavailable_calendar_is_unknown_and_says_why():
    result = check_restriction(no_calendar("the calendar file calendar.csv does not exist"), NOW)
    assert result.state == UNKNOWN and "does not exist" in result.reason


@pytest.mark.parametrize("when,state", [
    ("2026-12-10 12:30", RESTRICTED),     # release is 30 minutes ahead: the window opens exactly now
    ("2026-12-10 12:31", CLEAR),
    ("2026-12-10 12:00", RESTRICTED),     # at the release
    ("2026-12-10 11:30", RESTRICTED),     # 30 minutes after: the window closes exactly now
    ("2026-12-10 11:29", CLEAR),
])
def test_the_window_edges_are_inclusive(when, state):
    assert check([event(when=when)]).state == state


def test_an_active_release_is_reported_with_its_window_end_and_the_next_one():
    result = check([event("CPI", when="2026-12-10 11:50"), event("Retail sales", "other", when="2026-12-10 20:00")])
    assert result.state == RESTRICTED
    assert [e.name for e in result.active] == ["CPI"]
    assert result.restricted_until == at("2026-12-10 12:20")
    assert result.next_event.name == "Retail sales"


def test_the_window_end_is_when_the_last_active_release_is_done():
    result = check([event("early", when="2026-12-10 11:40"), event("late", "ppi", when="2026-12-10 12:20")])
    assert [e.name for e in result.active] == ["early", "late"]
    assert result.restricted_until == at("2026-12-10 12:50")


def test_medium_and_low_impact_are_ignored_unless_asked_for():
    medium = event("medium one", impact="medium", when="2026-12-10 12:10")
    assert check([medium]).state == CLEAR
    assert check([medium], RestrictionConfig(impacts=("high", "medium"))).state == RESTRICTED


def test_a_category_filter_narrows_the_window():
    cpi = event("CPI", "cpi", when="2026-12-10 12:10")
    nfp = event("Payrolls", "nfp", when="2026-12-10 12:10")
    cfg = RestrictionConfig(categories=("nfp",))
    assert [e.name for e in check([cpi, nfp], cfg).active] == ["Payrolls"]
    assert check([cpi], cfg).state == CLEAR


def test_the_window_size_is_configurable_and_zero_means_only_the_instant():
    cfg = RestrictionConfig(before_minutes=0, after_minutes=0)
    assert check([event(when="2026-12-10 12:00")], cfg).state == RESTRICTED
    assert check([event(when="2026-12-10 12:01")], cfg).state == CLEAR
    wide = RestrictionConfig(before_minutes=90, after_minutes=10)
    assert check([event(when="2026-12-10 13:30")], wide).state == RESTRICTED
    assert check([event(when="2026-12-10 11:49")], wide).state == CLEAR


def test_a_calendar_that_ends_before_the_horizon_is_unknown_not_clear():
    short = cal([event("old", when="2026-12-10 18:00", impact="low")])      # ends 6 h ahead, horizon is 24 h
    result = check_restriction(short, NOW)
    assert result.state == UNKNOWN and "24 hours" in result.reason
    assert result.covers_until == at("2026-12-10 18:00")


def test_a_calendar_exactly_as_long_as_the_horizon_is_clear():
    exact = cal([event("end", "other", when="2026-12-11 12:00", impact="low")])
    assert check_restriction(exact, NOW).state == CLEAR
    one_minute_short = cal([event("end", "other", when="2026-12-11 11:59", impact="low")])
    assert check_restriction(one_minute_short, NOW).state == UNKNOWN


def test_a_calendar_with_no_events_is_unknown():
    assert check_restriction(cal([]), NOW).state == UNKNOWN


def test_a_stale_calendar_is_unknown_but_an_active_release_in_it_still_restricts():
    assert check([event(when="2026-12-11 08:30")], state=STALE, reason="written 9 days ago").state == UNKNOWN
    result = check([event(when="2026-12-10 12:05")], state=STALE, reason="written 9 days ago")
    assert result.state == RESTRICTED


def test_rows_that_could_not_be_read_make_the_answer_unknown():
    result = check([], rejected=[(7, "impact 'huge' must be high, medium or low")])
    assert result.state == UNKNOWN and "line 7" in result.reason


def test_clear_means_the_calendar_was_current_and_covered_the_horizon():
    result = check([event(when="2026-12-10 20:00")])
    assert result.state == CLEAR and result.next_event.name == "CPI m/m"
    assert result.before_minutes == 30 and result.impacts == ("high",)


def test_naive_now_is_refused():
    with pytest.raises(MacroError):
        check_restriction(cal([]), NOW.replace(tzinfo=None))


@pytest.mark.parametrize("bad", [dict(before_minutes=-1), dict(after_minutes=721), dict(impacts=()),
                                 dict(impacts=("severe",)), dict(horizon_hours=0), dict(horizon_hours=169)])
def test_a_bad_restriction_config_is_refused(bad):
    with pytest.raises(MacroError):
        RestrictionConfig(**bad)
