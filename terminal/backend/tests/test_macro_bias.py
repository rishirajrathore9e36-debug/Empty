"""The gold bias rules, checked against numbers worked out by hand.

The boundary cases use values that are exact in binary floating point (halves, quarters, powers of two),
so "exactly at the threshold" really is exactly at it.
"""
import pytest

from goldterm.macro.bias import (BEARISH, BULLISH, INSUFFICIENT, NEUTRAL, BiasConfig, compute_bias,
                                 upcoming_events)
from goldterm.macro.catalog import MISSING_TOPICS
from goldterm.macro.types import STALE, MacroError

from macro_helpers import NOW, at, cal, event, moved, ser


def family(result, name):
    return next(f for f in result.families if f.family == name)


def factor(result, fid):
    return next(f for f in result.factors if f.id == fid)


def all_bullish():
    series = {"real10y": moved("real10y", 2.0, 1.85), "dollar_broad": moved("dollar_broad", 100.0, 98.0),
              "fed_target_upper": ser("fed_target_upper", [("2026-09-09", 4.75), ("2026-12-09", 4.5)])}
    return series, cal([event(actual=0.2, forecast=0.3)])


def test_every_family_bullish_gives_a_bullish_score_of_one():
    series, calendar = all_bullish()
    result = compute_bias(series, calendar, NOW)
    assert [f.vote for f in result.families] == [1, 1, 1, 1]
    assert result.score == 1.0 and result.bias == BULLISH and result.voting == 4


def test_mixed_families_use_the_written_weights():
    # rates +1 (0.30), dollar -1 (0.25), policy 0 (0.20), surprises unreadable (no calendar): 3 families vote.
    # (0.30 - 0.25 + 0) / (0.30 + 0.25 + 0.20) = 0.05 / 0.75 = 0.066667
    series = {"real10y": moved("real10y", 2.0, 1.85), "dollar_broad": moved("dollar_broad", 100.0, 102.0),
              "fed_target_upper": ser("fed_target_upper", [("2026-09-09", 4.5), ("2026-12-09", 4.5)])}
    result = compute_bias(series, None, NOW)
    assert result.voting == 3 and result.score == 0.066667 and result.bias == NEUTRAL
    assert family(result, "surprises").vote is None


def test_a_score_of_exactly_minus_point_four_is_bearish():
    # rates +1 (0.30), dollar -1 (0.25), policy -1 (0.20), surprises -1 (0.25): 0.30 - 0.70 = -0.40
    series = {"real10y": moved("real10y", 2.0, 1.85), "dollar_broad": moved("dollar_broad", 100.0, 102.0),
              "fed_target_upper": ser("fed_target_upper", [("2026-09-09", 4.25), ("2026-12-09", 4.5)])}
    calendar = cal([event(actual=0.4, forecast=0.3)])
    result = compute_bias(series, calendar, NOW)
    assert result.score == -0.4 and result.bias == BEARISH


def test_a_score_of_exactly_plus_point_four_is_bullish():
    # rates -1 (0.30), dollar +1 (0.25), policy +1 (0.20), surprises +1 (0.25): -0.30 + 0.70 = +0.40
    series = {"real10y": moved("real10y", 2.0, 2.2), "dollar_broad": moved("dollar_broad", 100.0, 98.0),
              "fed_target_upper": ser("fed_target_upper", [("2026-09-09", 4.75), ("2026-12-09", 4.5)])}
    calendar = cal([event(actual=0.2, forecast=0.3)])
    result = compute_bias(series, calendar, NOW)
    assert result.score == 0.4 and result.bias == BULLISH


def test_fewer_than_two_voting_families_is_insufficient_data_not_a_guess():
    result = compute_bias({"real10y": moved("real10y", 2.0, 1.85)}, None, NOW)
    assert result.bias == INSUFFICIENT and result.score is None and result.voting == 1


def test_no_data_at_all_is_insufficient_data():
    result = compute_bias({}, None, NOW)
    assert result.bias == INSUFFICIENT and result.score is None and result.voting == 0
    assert all(f.vote is None for f in result.families)


def test_a_stale_series_does_not_vote():
    # 9 days old (the limit is 7) and with a full 28 days of history, so only its staleness keeps it from voting
    stale = ser("real10y", [("2026-11-03", 2.0), ("2026-12-01", 1.85)])
    assert stale.state == STALE and compute_bias({"real10y": ser("real10y", [("2026-11-03", 2.0), ("2026-12-01", 1.85)],
                                                                 state=None)}, None, NOW).voting == 0
    result = compute_bias({"real10y": stale, "dollar_broad": moved("dollar_broad", 100.0, 98.0),
                           "fed_target_upper": moved("fed_target_upper", 4.5, 4.5)}, None, NOW)
    assert family(result, "rates").vote is None
    assert "is stale" in factor(result, "real10y_trend").explanation


@pytest.mark.parametrize("earlier,latest,word", [(2.5, 2.375, BULLISH), (2.375, 2.5, BEARISH), (2.5, 2.4375, NEUTRAL),
                                                 (2.5, 2.5625, NEUTRAL)])
def test_the_real_yield_threshold_is_inclusive(earlier, latest, word):
    cfg = BiasConfig(real_yield_pp=0.125)
    result = compute_bias({"real10y": moved("real10y", earlier, latest)}, None, NOW, cfg)
    assert factor(result, "real10y_trend").direction == word


def test_the_dollar_threshold_is_inclusive_and_measured_in_percent():
    # 128.0 to 127.5 is -0.390625 percent, exactly. A threshold of exactly that size counts.
    cfg = BiasConfig(dollar_pct=0.390625)
    down = compute_bias({"dollar_broad": moved("dollar_broad", 128.0, 127.5)}, None, NOW, cfg)
    up = compute_bias({"dollar_broad": moved("dollar_broad", 128.0, 128.5)}, None, NOW, cfg)
    flat = compute_bias({"dollar_broad": moved("dollar_broad", 128.0, 127.75)}, None, NOW, cfg)
    assert factor(down, "dollar_broad_trend").direction == BULLISH
    assert factor(up, "dollar_broad_trend").direction == BEARISH
    assert factor(flat, "dollar_broad_trend").direction == NEUTRAL


def test_the_dollar_is_judged_by_its_percentage_change_not_its_point_change():
    # 400 to 398.5 is 1.5 points but only -0.375 percent: below the 0.5 percent threshold, so neutral
    small = compute_bias({"dollar_broad": moved("dollar_broad", 400.0, 398.5)}, None, NOW)
    assert factor(small, "dollar_broad_trend").direction == NEUTRAL
    # 40 to 39.7 is 0.3 points but -0.75 percent: above the threshold, so bullish
    large = compute_bias({"dollar_broad": moved("dollar_broad", 40.0, 39.7)}, None, NOW)
    assert factor(large, "dollar_broad_trend").direction == BULLISH


def test_each_rule_uses_its_own_threshold():
    # real yield 0.10, nominal yields 0.15, policy 0.10 by default: a 0.125 fall splits them
    fall = lambda sid: compute_bias({sid: moved(sid, 4.0, 3.875)}, None, NOW)
    assert factor(fall("real10y"), "real10y_trend").direction == BULLISH
    assert factor(fall("us10y"), "us10y_trend").direction == NEUTRAL
    assert factor(fall("us2y"), "us2y_trend").direction == NEUTRAL
    cut = ser("fed_target_upper", [("2026-09-09", 4.75), ("2026-12-09", 4.625)])
    assert factor(compute_bias({"fed_target_upper": cut}, None, NOW), "fed_target_upper_trend").direction == BULLISH
    assert factor(compute_bias({"fed_target_upper": cut}, None, NOW, BiasConfig(policy_pp=0.5)),
                  "fed_target_upper_trend").direction == NEUTRAL
    # and each threshold is read from its own setting
    cfg = BiasConfig(real_yield_pp=0.5, nominal_yield_pp=0.05, dollar_pct=5.0)
    assert factor(compute_bias({"real10y": moved("real10y", 4.0, 3.875)}, None, NOW, cfg), "real10y_trend").direction == NEUTRAL
    assert factor(compute_bias({"us2y": moved("us2y", 4.0, 3.875)}, None, NOW, cfg), "us2y_trend").direction == BULLISH
    assert factor(compute_bias({"us10y": moved("us10y", 4.0, 3.875)}, None, NOW, cfg), "us10y_trend").direction == BULLISH


def test_policy_cut_is_bullish_hike_is_bearish_hold_is_neutral():
    def run(then, now_):
        return compute_bias({"fed_target_upper": ser("fed_target_upper", [("2026-09-09", then), ("2026-12-09", now_)])},
                            None, NOW)
    assert factor(run(4.75, 4.5), "fed_target_upper_trend").direction == BULLISH
    assert factor(run(4.5, 4.75), "fed_target_upper_trend").direction == BEARISH
    assert factor(run(4.5, 4.5), "fed_target_upper_trend").direction == NEUTRAL


def test_rates_family_needs_agreement_and_disagreement_is_neutral():
    series = {"real10y": moved("real10y", 2.0, 1.8), "us10y": moved("us10y", 4.0, 4.3)}
    result = compute_bias(series, None, NOW)
    assert family(result, "rates").vote == 0
    assert "disagree" in family(result, "rates").reason


def test_one_family_member_missing_leaves_the_others_to_decide():
    result = compute_bias({"real10y": moved("real10y", 2.0, 1.8)}, None, NOW)
    assert family(result, "rates").vote == 1
    assert factor(result, "us10y_trend").direction == "unavailable"
    assert factor(result, "us2y_trend").direction == "unavailable"


def test_lookback_must_really_reach_back():
    # the older point is only 10 days before the latest: that is not a 28-day change
    short = ser("real10y", [("2026-11-29", 2.0), ("2026-12-09", 1.8)])
    result = compute_bias({"real10y": short}, None, NOW)
    assert factor(result, "real10y_trend").direction == "unavailable"
    # and a gap of 60 days is more than 28 days plus the slack: no silent stretch
    gap = ser("real10y", [("2026-10-09", 2.0), ("2026-12-09", 1.8)])
    assert factor(compute_bias({"real10y": gap}, None, NOW), "real10y_trend").direction == "unavailable"


def test_data_points_name_the_series_period_and_value():
    result = compute_bias({"real10y": moved("real10y", 2.0, 1.85)}, None, NOW)
    first, last = factor(result, "real10y_trend").points
    assert (first.period, first.value, last.period, last.value) == ("2026-11-09", 2.0, "2026-12-09", 1.85)
    assert "real yield" in first.label and last.source == "test source"
    text = factor(result, "real10y_trend").explanation
    assert "-0.15" in text and "2026-11-09" in text and "2026-12-09" in text


# ----------------------------------------------------------------- data surprises
def surprises(events, **kw):
    return compute_bias({}, cal(events, **kw), NOW)


def test_hotter_inflation_is_bearish_cooler_is_bullish():
    hot = surprises([event(actual=0.4, forecast=0.3)])
    cool = surprises([event(actual=0.2, forecast=0.3)])
    assert family(hot, "surprises").vote == -1 and family(cool, "surprises").vote == 1


def test_a_higher_unemployment_rate_than_forecast_is_bullish():
    higher = surprises([event("Unemployment rate", "unemployment", actual=4.4, forecast=4.3, unit="%")])
    lower = surprises([event("Unemployment rate", "unemployment", actual=4.2, forecast=4.3, unit="%")])
    assert family(higher, "surprises").vote == 1 and family(lower, "surprises").vote == -1


def test_stronger_jobs_and_growth_are_bearish():
    jobs = surprises([event("Nonfarm payrolls", "nfp", actual=250, forecast=180, unit="k")])
    growth = surprises([event("GDP q/q", "gdp", actual=2.5, forecast=2.0)])
    assert family(jobs, "surprises").vote == -1 and family(growth, "surprises").vote == -1


def test_a_bigger_than_expected_hike_is_bearish():
    assert family(surprises([event("Fed rate decision", "fed_rate", actual=5.0, forecast=4.75)]),
                  "surprises").vote == -1


def test_a_release_in_line_with_the_forecast_votes_neutral():
    result = surprises([event(actual=0.3, forecast=0.3)])
    assert family(result, "surprises").vote == 0
    assert "matched the forecast" in factor(result, "surprise_0").explanation


def test_several_surprises_are_netted_into_one_vote():
    events = [event("CPI m/m", actual=0.4, forecast=0.3, when="2026-12-09 13:30"),
              event("PPI m/m", "ppi", actual=0.5, forecast=0.2, when="2026-12-08 13:30"),
              event("Unemployment rate", "unemployment", actual=4.4, forecast=4.3, when="2026-12-05 13:30")]
    result = surprises(events)
    # CPI -1, PPI -1, unemployment +1: net -1
    assert family(result, "surprises").vote == -1
    assert "2 bearish" in family(result, "surprises").reason and "1 bullish" in family(result, "surprises").reason


def test_an_even_split_is_neutral():
    events = [event("CPI m/m", actual=0.4, forecast=0.3, when="2026-12-09 13:30"),
              event("Core CPI m/m", "core_cpi", actual=0.2, forecast=0.3, when="2026-12-09 13:30")]
    assert family(surprises(events), "surprises").vote == 0


def test_old_future_incomplete_and_other_events_never_vote():
    events = [event("old", actual=0.4, forecast=0.3, when="2026-11-20 13:30"),         # 20 days ago
              event("future", actual=0.4, forecast=0.3, when="2026-12-11 13:30"),      # tomorrow
              event("no forecast", actual=0.4, when="2026-12-09 13:30"),
              event("no actual", forecast=0.3, when="2026-12-09 14:30"),
              event("other", "other", actual=9, forecast=1, when="2026-12-09 15:30")]
    result = surprises(events)
    assert family(result, "surprises").vote is None
    assert factor(result, "surprises_none").direction == "unavailable"


def test_an_event_released_a_moment_ago_counts_but_one_a_moment_from_now_does_not():
    just_before = event(actual=0.4, forecast=0.3, when="2026-12-10 12:00")     # exactly now
    just_after = event("later", actual=0.1, forecast=0.3, when="2026-12-10 12:01")
    result = surprises([just_before, just_after])
    assert [f.id for f in result.factors if f.id.startswith("surprise_")] == ["surprise_0"]
    assert family(result, "surprises").vote == -1


def test_the_window_edge_is_inclusive_at_fourteen_days():
    edge = event(actual=0.4, forecast=0.3, when="2026-11-26 12:00")            # exactly 14 days before now
    beyond = event("beyond", actual=0.4, forecast=0.3, when="2026-11-26 11:59")
    assert family(surprises([edge]), "surprises").vote == -1
    assert family(surprises([beyond]), "surprises").vote is None


def test_a_stale_or_missing_calendar_gives_no_surprise_vote():
    stale = surprises([event(actual=0.4, forecast=0.3)], state=STALE, reason="old file")
    assert family(stale, "surprises").vote is None
    assert "stale" in factor(stale, "surprises_calendar").explanation
    assert family(compute_bias({}, None, NOW), "surprises").vote is None


# ----------------------------------------------------------------- context, missing topics, config
def test_vix_is_context_and_never_changes_the_outcome():
    series, calendar = all_bullish()
    without = compute_bias(series, calendar, NOW)
    with_vix = compute_bias({**series, "vix": moved("vix", 15.0, 35.0)}, calendar, NOW)
    assert (without.bias, without.score, without.voting) == (with_vix.bias, with_vix.score, with_vix.voting)
    assert factor(with_vix, "vix_context").direction == "context"
    assert factor(without, "vix_context").direction == "unavailable"


def test_things_nobody_provides_are_always_listed_as_unavailable():
    result = compute_bias({}, None, NOW)
    for tid, title, _why in MISSING_TOPICS:
        item = factor(result, "missing_" + tid)
        assert item.direction == "unavailable" and item.title == title and not item.points
    titles = " ".join(f.title for f in result.factors)
    assert "DXY" in titles and "Geopolitical" in titles and "Central-bank" in titles


def test_the_broad_dollar_index_is_not_called_dxy():
    result = compute_bias({"dollar_broad": moved("dollar_broad", 100.0, 98.0)}, None, NOW)
    assert "DXY" not in factor(result, "dollar_broad_trend").title.replace("not DXY", "")
    assert "Broad" in factor(result, "dollar_broad_trend").title


def test_the_caveat_says_these_are_rules_of_thumb_and_the_risk_engine_ignores_them():
    result = compute_bias({}, None, NOW)
    assert "not a forecast" in result.caveat and "Risk Engine does not read them" in result.caveat


def test_a_naive_now_is_refused():
    with pytest.raises(MacroError):
        compute_bias({}, None, NOW.replace(tzinfo=None))


@pytest.mark.parametrize("bad", [dict(rates_days=0), dict(dollar_days=401), dict(real_yield_pp=0), dict(threshold=0),
                                 dict(threshold=1.5), dict(min_families=0), dict(min_families=5),
                                 dict(weights=(("rates", 1.0),)), dict(lookback_slack_days=-1),
                                 dict(weights=(("rates", 0.3), ("dollar", 0.3), ("policy", 0.2), ("surprises", 0.0)))])
def test_a_bad_bias_config_is_refused(bad):
    with pytest.raises(MacroError):
        BiasConfig(**bad)


def test_weights_can_be_changed_and_change_the_score():
    series = {"real10y": moved("real10y", 2.0, 1.85), "dollar_broad": moved("dollar_broad", 100.0, 102.0)}
    equal = BiasConfig(weights=(("rates", 1.0), ("dollar", 1.0), ("policy", 1.0), ("surprises", 1.0)))
    assert compute_bias(series, None, NOW, equal).score == 0.0
    rates_heavy = BiasConfig(weights=(("rates", 3.0), ("dollar", 1.0), ("policy", 1.0), ("surprises", 1.0)))
    assert compute_bias(series, None, NOW, rates_heavy).score == 0.5       # (3 - 1) / 4


# ----------------------------------------------------------------- upcoming events
def test_upcoming_events_lists_only_future_matching_events_inside_the_horizon():
    calendar = cal([event("past", when="2026-12-10 11:00"),
                    event("now", when="2026-12-10 12:00"),
                    event("soon", when="2026-12-11 13:30"),
                    event("edge", when="2026-12-13 12:00"),
                    event("beyond", when="2026-12-13 12:01"),
                    event("low", impact="low", when="2026-12-11 14:00")])
    assert [e.name for e in upcoming_events(calendar, NOW, 72)] == ["now", "soon", "edge"]
    assert [e.name for e in upcoming_events(calendar, NOW, 72, ("high", "low"))] == ["now", "soon", "low", "edge"]
    assert upcoming_events(None, NOW) == ()


def test_the_bias_never_reads_the_wall_clock(monkeypatch):
    import datetime as real

    class Boom(real.datetime):
        @classmethod
        def now(cls, tz=None):
            raise AssertionError("the bias rules must use the clock they are given")
    monkeypatch.setattr("goldterm.macro.bias.datetime", Boom)
    series, calendar = all_bullish()
    assert compute_bias(series, calendar, NOW).bias == BULLISH
