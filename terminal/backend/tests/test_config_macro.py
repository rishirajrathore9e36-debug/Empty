"""Macro settings: strict, and the FRED key never shows up in a printout."""
from pathlib import Path

import pytest

from goldterm.config import ConfigError, Settings

KEY = "abcdef0123456789abcdef0123456789"


def env(**kw):
    return Settings.from_env(kw)


def test_the_defaults_have_no_provider_no_calendar_and_a_thirty_minute_window():
    s = Settings()
    assert (s.macro_provider, s.fred_api_key, s.calendar_file) == ("none", None, None)
    assert (s.news_before_minutes, s.news_after_minutes, s.news_impacts, s.news_categories) == (30, 30, ("high",), ())
    assert (s.macro_refresh_seconds, s.calendar_max_age_days, s.news_horizon_hours) == (900.0, 7.0, 24)


def test_fred_needs_a_key_and_the_key_needs_the_right_shape():
    with pytest.raises(ConfigError, match="needs GT_FRED_API_KEY"):
        env(GT_MACRO_PROVIDER="fred")
    for bad in ("short", KEY.upper(), KEY + "x", "a b" * 11):
        with pytest.raises(ConfigError, match="32 lowercase"):
            env(GT_MACRO_PROVIDER="fred", GT_FRED_API_KEY=bad)
    assert env(GT_MACRO_PROVIDER="FRED", GT_FRED_API_KEY=KEY).fred_api_key == KEY


def test_a_key_without_the_provider_is_refused_instead_of_silently_ignored():
    with pytest.raises(ConfigError, match="GT_MACRO_PROVIDER is not fred"):
        env(GT_FRED_API_KEY=KEY)


def test_a_bad_key_is_not_echoed_in_the_error():
    secret = "SuperSecretValueThatIsLongEnoughToLookLikeAKey123"
    with pytest.raises(ConfigError) as err:
        env(GT_MACRO_PROVIDER="fred", GT_FRED_API_KEY=secret)
    assert secret not in str(err.value)


def test_the_key_is_not_in_repr_or_str_of_the_settings():
    s = env(GT_MACRO_PROVIDER="fred", GT_FRED_API_KEY=KEY)
    assert KEY not in repr(s) and KEY not in str(s)


def test_an_unknown_provider_is_refused():
    with pytest.raises(ConfigError, match="none or fred"):
        env(GT_MACRO_PROVIDER="yahoo")


def test_the_calendar_file_is_resolved_and_may_be_missing_at_start():
    s = env(GT_CALENDAR_FILE="~/not-there/calendar.csv")
    assert isinstance(s.calendar_file, Path) and s.calendar_file.is_absolute() and s.calendar_file.name == "calendar.csv"


@pytest.mark.parametrize("name,value", [
    ("GT_MACRO_REFRESH_SECONDS", "59"), ("GT_MACRO_REFRESH_SECONDS", "3601"), ("GT_MACRO_REFRESH_SECONDS", "x"),
    ("GT_CALENDAR_MAX_AGE_DAYS", "0.5"), ("GT_CALENDAR_MAX_AGE_DAYS", "61"),
    ("GT_NEWS_BEFORE_MINUTES", "-1"), ("GT_NEWS_BEFORE_MINUTES", "721"), ("GT_NEWS_AFTER_MINUTES", "721"),
    ("GT_NEWS_HORIZON_HOURS", "0"), ("GT_NEWS_HORIZON_HOURS", "169"),
    ("GT_NEWS_IMPACTS", "severe"), ("GT_NEWS_IMPACTS", "high,high"), ("GT_NEWS_CATEGORIES", "inflation"),
    ("GT_NEWS_CATEGORIES", "cpi,cpi"),
])
def test_out_of_range_macro_settings_are_refused_and_name_the_setting(name, value):
    with pytest.raises(ConfigError) as err:
        env(**{name: value})
    assert name in str(err.value)


def test_news_settings_are_read_from_the_environment():
    s = env(GT_NEWS_BEFORE_MINUTES="45", GT_NEWS_AFTER_MINUTES="15", GT_NEWS_IMPACTS="High, Medium",
            GT_NEWS_CATEGORIES="cpi,nfp", GT_NEWS_HORIZON_HOURS="48", GT_MACRO_REFRESH_SECONDS="120",
            GT_CALENDAR_MAX_AGE_DAYS="3")
    assert (s.news_before_minutes, s.news_after_minutes) == (45, 15)
    assert s.news_impacts == ("high", "medium") and s.news_categories == ("cpi", "nfp")
    assert (s.news_horizon_hours, s.macro_refresh_seconds, s.calendar_max_age_days) == (48, 120.0, 3.0)
