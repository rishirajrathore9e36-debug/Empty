"""Volatility regime and breakouts, previous day and week levels, and the multi-timeframe report. Each rule is
checked on a path small enough to work out by hand; the comments give the arithmetic."""
import datetime as dt
import json
from types import SimpleNamespace

import pytest

from analysis_helpers import SWEEP_ROWS, T0, mirror, ohlc, walk
from goldterm.analysis import (AnalysisConfig, AnalysisError, Bar, PriorLevels, analyze, mtf_report, prior_levels)
from goldterm.analysis import levels as lv
from goldterm.analysis import mtf
from goldterm.analysis.mtf import DEFAULT_WEIGHTS, STEP_SECONDS, MtfConfig, bias_of, combine, family_votes, parse_weights
from goldterm.analysis.structure import Sweep

approx = pytest.approx
DAY = 86400


# ------------------------------------------------------------------ volatility regime
def flat_bars(ranges, step=60):
    """open = close = 10 and low = 10, so each bar's true range is its own high minus 10."""
    return [Bar(T0 + i * step, 10, 10 + r, 10, 10) for i, r in enumerate(ranges)]


def regime_of(bars, **kw):
    return analyze(bars, AnalysisConfig(**kw)).regime


def test_volatility_regime_by_hand():
    # atr_period 1 makes the ATR each bar's own range: 1 1 1 3 1 1 0.2. The average over three bars is
    # 1, 5/3, 5/3, 5/3, 2.2/3 from the third bar on, so the ratios are 1, 1.8, 0.6, 0.6, 0.2 / (2.2/3).
    res = regime_of(flat_bars([1, 1, 1, 3, 1, 1, 0.2]), atr_period=1, vol_mean_window=3)
    assert res.ratio[:2] == [None, None]
    assert res.ratio[2:] == approx([1.0, 1.8, 0.6, 0.6, 0.2 / (2.2 / 3)])
    assert res.volatility == [None, None, "normal", "expansion", "contraction", "contraction", "contraction"]


def test_the_regime_thresholds_are_inclusive():
    up = regime_of(flat_bars([3, 5]), atr_period=1, vol_mean_window=2)       # 5 / mean(3, 5) = 1.25 exactly
    assert up.ratio[1] == 1.25 and up.volatility[1] == "expansion"
    down = regime_of(flat_bars([5, 3]), atr_period=1, vol_mean_window=2)     # 3 / mean(5, 3) = 0.75 exactly
    assert down.ratio[1] == 0.75 and down.volatility[1] == "contraction"
    just_inside = regime_of(flat_bars([4, 5]), atr_period=1, vol_mean_window=2)   # 5 / 4.5 = 1.11
    assert just_inside.volatility[1] == "normal"


def test_the_thresholds_can_be_changed():
    res = regime_of(flat_bars([4, 5]), atr_period=1, vol_mean_window=2, vol_expansion=1.1)
    assert res.volatility[1] == "expansion"


def test_no_volatility_at_all_is_not_a_ratio():
    res = regime_of(flat_bars([0, 0, 0, 0]), atr_period=1, vol_mean_window=2)
    assert res.ratio == [None] * 4 and res.volatility == [None] * 4


def test_the_ratio_waits_until_the_atr_exists_across_the_whole_window():
    # ATR(3) first exists at index 2, so the first window of three ATRs ends at index 4
    res = regime_of(flat_bars([1] * 8), atr_period=3, vol_mean_window=3)
    assert [i for i, r in enumerate(res.ratio) if r is not None][0] == 4
    assert res.ratio[4] == approx(1.0)


# ------------------------------------------------------------------ breakouts
BREAKOUT_ROWS = [(10, 11, 9, 10)] * 3 + [(10, 12, 10, 11.5), (11.5, 13, 11.4, 12.5), (12.5, 12.8, 10.8, 10.9),
                                         (10.9, 11, 8, 8.5), (8.5, 9.5, 8.2, 9.0)]
BREAKOUT_CFG = dict(breakout_window=3, breakout_fail_bars=2)


def test_breakouts_and_failed_breakouts_by_hand():
    res = regime_of(ohlc(BREAKOUT_ROWS), **BREAKOUT_CFG)
    # bar 3 closes at 11.5 above the highest high of the three bars before it (11): a breakout up.
    # Bar 4 closes at 12.5 above 12 as well, but it continues the run, so it is not a new breakout.
    # Bar 5 closes at 10.9, back below 11, two bars after the breakout: that breakout failed.
    # Bar 6 closes at 8.5 below the lowest low of the three before it (10): a breakout down. Only one bar
    # follows it, and the window to judge it is two bars, so it is neither confirmed nor failed.
    assert [(b.direction, b.index, b.level) for b in res.breakouts] == [("up", 3, 11), ("down", 6, 10)]
    assert [(f.direction, f.breakout_index, f.index, f.level) for f in res.failed] == [("up", 3, 5, 11)]


def test_closing_exactly_at_the_level_is_back_inside():
    rows = [(10, 11, 9, 10)] * 3 + [(10, 12, 10, 11.5), (11.5, 11.6, 10.9, 11.0)]
    res = regime_of(ohlc(rows), **BREAKOUT_CFG)
    assert [(f.breakout_index, f.index) for f in res.failed] == [(3, 4)]


def test_a_wick_beyond_the_range_is_not_a_breakout_only_a_close_is():
    up = [(10, 11, 9, 10)] * 3 + [(10, 12, 10, 10.5)]           # reaches 12, above the range's 11, and closes inside it
    down = [(10, 11, 9, 10)] * 3 + [(10, 10.5, 8, 9.5)]         # reaches 8, below the range's 9, and closes inside it
    assert regime_of(ohlc(up), **BREAKOUT_CFG).breakouts == []
    assert regime_of(ohlc(down), **BREAKOUT_CFG).breakouts == []


def test_a_breakout_fails_once_at_the_first_close_back_inside():
    # bars 4 and 5 both close back at or below the level 11 within the two-bar window: one failure, stamped at bar 4
    rows = [(10, 11, 9, 10)] * 3 + [(10, 12, 10, 11.5), (11.5, 11.6, 10.9, 11.0), (11.0, 11.1, 10.5, 10.6)]
    res = regime_of(ohlc(rows), **BREAKOUT_CFG)
    assert [(f.breakout_index, f.index) for f in res.failed] == [(3, 4)]


def test_a_close_back_inside_after_the_window_is_not_a_failure():
    rows = [(10, 11, 9, 10)] * 3 + [(10, 12, 10, 11.5), (11.5, 13, 11.4, 12.5), (12.5, 13.5, 12.4, 13.0),
                                    (13.0, 13.1, 10.9, 10.9)]
    res = regime_of(ohlc(rows), **BREAKOUT_CFG)
    assert [b.index for b in res.breakouts] == [3]
    assert res.failed == []                      # bar 6 is the third bar after the breakout, and the window is two


def test_breakout_state_as_of_each_bar():
    a = analyze(ohlc(BREAKOUT_ROWS), AnalysisConfig(**BREAKOUT_CFG))
    assert a.at(2)["regime"]["breakout"] is None
    s = a.at(4)["regime"]
    assert (s["breakout"]["direction"], s["breakout"]["index"], s["breakout"]["bars_ago"]) == ("up", 3, 1)
    assert s["failed_breakout"] is None          # it had not failed yet
    f = a.at(5)["regime"]["failed_breakout"]
    assert (f["breakout_index"], f["index"], f["bars_ago"], f["level"]) == (3, 5, 0, 11)
    assert a.at(6)["regime"]["breakout"]["direction"] == "down"      # the latest breakout is the one reported


def test_old_breakouts_drop_out_of_the_recent_window():
    a = analyze(ohlc(BREAKOUT_ROWS), AnalysisConfig(recent_bars=2, **BREAKOUT_CFG))
    assert a.at(5)["regime"]["breakout"] is None             # bar 3 is not within the last two bars of bar 5
    assert a.at(5)["regime"]["failed_breakout"] is not None  # but the failure at bar 5 is


# ------------------------------------------------------------------ previous day and previous week
def utc(y, m, d, h=0, mi=0, s=0):
    return int(dt.datetime(y, m, d, h, mi, s, tzinfo=dt.timezone.utc).timestamp())


def d1(y, m, d, high, low, offset=2):
    """The daily candle of broker date y-m-d when the server clock is `offset` hours ahead of UTC. It opens at
    server midnight, which is `offset` hours before UTC midnight."""
    mid = (high + low) / 2
    return Bar(utc(y, m, d) - offset * 3600, mid, high, low, mid)


def series(*weeks, offset=2):
    return [d1(*row, offset=offset) for week in weeks for row in week]


# (year, month, day, high, low), Monday to Friday of the broker's week
WEEK_Z = [(2026, 11, 23, 1950, 1930), (2026, 11, 24, 1960, 1935), (2026, 11, 25, 1970, 1920), (2026, 11, 26, 1990, 1940),
          (2026, 11, 27, 1980, 1945)]
WEEK_A = [(2026, 11, 30, 2010, 1990), (2026, 12, 1, 2030, 2000), (2026, 12, 2, 2025, 1980), (2026, 12, 3, 2050, 2010),
          (2026, 12, 4, 2040, 2005)]
WEEK_B = [(2026, 12, 7, 2060, 2020), (2026, 12, 8, 2070, 2035), (2026, 12, 9, 2080, 2040), (2026, 12, 10, 2090, 2050),
          (2026, 12, 11, 2100, 2060)]


def test_previous_day_and_week_in_the_middle_of_a_week():
    got = prior_levels(series(WEEK_A, WEEK_B), utc(2026, 12, 9, 10))     # Wednesday, 12:00 on the broker's clock
    assert (got.pdh, got.pdl) == (2070, 2035)                             # Tuesday's candle, complete since 22:00 UTC Tuesday
    assert got.days_back == 1 and got.day_open == utc(2026, 12, 7, 22)
    # last week is week A: the highest high is Thursday's 2050 and the lowest low is Wednesday's 1980
    assert (got.pwh, got.pwl) == (2050, 1980)
    assert got.week_bars == 5 and got.week_open == utc(2026, 11, 29, 22)


def test_on_a_monday_the_previous_day_is_the_friday_before():
    got = prior_levels(series(WEEK_A, WEEK_B), utc(2026, 12, 7, 10))
    assert (got.pdh, got.pdl, got.days_back) == (2040, 2005, 3)
    assert (got.pwh, got.pwl, got.week_bars) == (2050, 1980, 5)


def test_a_candle_counts_only_once_it_is_complete():
    daily = series(WEEK_A, WEEK_B)
    tuesday_open = utc(2026, 12, 7, 22)
    assert daily[6].time == tuesday_open
    before = prior_levels(daily, tuesday_open + DAY - 1)      # one second before Tuesday's candle completes
    assert (before.pdh, before.pdl, before.days_back) == (2060, 2020, 1)      # still Monday's
    after = prior_levels(daily, tuesday_open + DAY)
    assert (after.pdh, after.pdl, after.days_back) == (2070, 2035, 1)


def test_with_no_complete_candle_every_level_is_none():
    assert prior_levels([], utc(2026, 12, 9)) == PriorLevels()
    one = series(WEEK_A)[:1]
    assert prior_levels(one, one[0].time + DAY - 1) == PriorLevels()


def test_the_week_in_progress_is_never_the_previous_week():
    daily = series(WEEK_A)
    got = prior_levels(daily, utc(2026, 12, 3, 10))           # Thursday: Monday to Wednesday are complete
    assert (got.pdh, got.pdl, got.days_back) == (2025, 1980, 1)
    assert (got.pwh, got.pwl, got.week_bars, got.week_open) == (None, None, 0, None)
    got = prior_levels(daily, utc(2026, 12, 7, 10))           # the next Monday: week A is now the previous week
    assert (got.pwh, got.pwl, got.week_bars) == (2050, 1980, 5)


def test_a_short_week_uses_the_candles_there_are():
    short = [row for i, row in enumerate(WEEK_A) if i != 2]   # no Wednesday, so 1980 is gone
    got = prior_levels(series(short, WEEK_B), utc(2026, 12, 9, 10))
    assert (got.pwh, got.pwl, got.week_bars) == (2050, 1990, 4)


def test_at_a_weekend_the_week_that_just_ended_is_the_current_week():
    daily = series(WEEK_Z, WEEK_A)
    got = prior_levels(daily, utc(2026, 12, 5, 12))           # Saturday
    assert (got.pdh, got.pdl, got.days_back) == (2040, 2005, 1)
    assert (got.pwh, got.pwl) == (1990, 1920)                 # the week before week A


SUMMER_0 = [(2026, 6, 29, 3010, 2990), (2026, 6, 30, 3020, 2995), (2026, 7, 1, 3030, 3000), (2026, 7, 2, 3040, 3005),
            (2026, 7, 3, 3035, 3010)]
SUMMER_1 = [(2026, 7, 6, 3100, 3050), (2026, 7, 7, 3120, 3060), (2026, 7, 8, 3130, 3070), (2026, 7, 9, 3150, 3040),
            (2026, 7, 10, 3140, 3080)]


def test_a_server_three_hours_ahead_of_utc_gets_the_same_answer():
    # in summer the daily candles open at 21:00 UTC
    daily = series(SUMMER_0, SUMMER_1, offset=3)
    assert daily[5].time == utc(2026, 7, 5, 21)
    got = prior_levels(daily, utc(2026, 7, 13, 10))
    assert (got.pdh, got.pdl, got.days_back) == (3140, 3080, 3)
    assert (got.pwh, got.pwl, got.week_bars, got.week_open) == (3150, 3040, 5, utc(2026, 7, 5, 21))


AUTUMN_1 = [(2026, 10, 26, 4010, 3990), (2026, 10, 27, 4020, 3995), (2026, 10, 28, 4030, 3980), (2026, 10, 29, 4060, 4000),
            (2026, 10, 30, 4040, 4005)]
AUTUMN_2 = [(2026, 11, 2, 4050, 4010), (2026, 11, 3, 4070, 4020), (2026, 11, 4, 4090, 4030), (2026, 11, 5, 4080, 4000),
            (2026, 11, 6, 4100, 4035)]


def autumn():
    # the server clock moves from UTC+3 to UTC+2 over the weekend of 31 October, so the first week opens at 21:00 UTC
    # and the second at 22:00 UTC
    return series(AUTUMN_1, offset=3) + series(AUTUMN_2, offset=2)


def test_weeks_are_grouped_correctly_across_a_clock_change():
    daily = autumn()
    got = prior_levels(daily, utc(2026, 11, 9, 10))
    assert (got.pdh, got.pdl, got.days_back) == (4100, 4035, 3)
    assert (got.pwh, got.pwl, got.week_bars, got.week_open) == (4100, 4000, 5, utc(2026, 11, 1, 22))
    # on the Friday of the second week the previous week is the first, whose candles open an hour earlier
    got = prior_levels(daily, utc(2026, 11, 6, 10))
    assert (got.pdh, got.pdl, got.days_back) == (4080, 4000, 1)
    assert (got.pwh, got.pwl, got.week_bars, got.week_open) == (4060, 3980, 5, utc(2026, 10, 25, 21))


def test_after_a_clock_change_the_documented_limit_applies_for_one_hour():
    # Until a candle recorded under the new offset completes, the broker day of `as_of` is read with the old offset.
    # Clock moved back (UTC+3 to UTC+2): in the hour before server midnight on the first Monday the day is read a
    # day late, so days_back is 4 instead of 3. The levels themselves are right.
    daily = autumn()
    late = prior_levels(daily, utc(2026, 11, 2, 21, 30))
    assert late.days_back == 4 and (late.pdh, late.pdl) == (4040, 4005) and (late.pwh, late.pwl) == (4060, 3980)
    assert prior_levels(daily, utc(2026, 11, 2, 20, 30)).days_back == 3
    # Clock moved forward (UTC+2 to UTC+3): in the first hour after the weekly open the broker's Monday is read as the
    # Sunday before, so days_back is 2 instead of 3 and the week is read one week early.
    spring_0 = [(2026, 2, 23, 5010, 4990), (2026, 2, 24, 5020, 4995), (2026, 2, 25, 5030, 4980), (2026, 2, 26, 5060, 5000),
                (2026, 2, 27, 5040, 5005)]
    spring_1 = [(2026, 3, 2, 5050, 5010), (2026, 3, 3, 5070, 5020), (2026, 3, 4, 5090, 5030), (2026, 3, 5, 5080, 5000),
                (2026, 3, 6, 5100, 5035)]
    daily = series(spring_0, spring_1)
    early = prior_levels(daily, utc(2026, 3, 8, 21, 30))
    assert early.days_back == 2 and (early.pdh, early.pdl) == (5100, 5035)
    assert (early.pwh, early.pwl) == (5060, 4980)             # week one, where week two is the true previous week
    right = prior_levels(daily, utc(2026, 3, 8, 22, 0))
    assert right.days_back == 3 and (right.pwh, right.pwl) == (5100, 5000)


@pytest.mark.parametrize("offset_hours", [-11, -5, -4, 0, 1, 2, 3, 3.5, 5.5, 8, 11])
def test_a_daily_candle_gets_the_date_on_the_broker_clock_at_its_open(offset_hours):
    offset = int(offset_hours * 3600)
    day = (dt.date(2026, 12, 8) - dt.date(1970, 1, 1)).days
    assert lv._day_id(day * DAY - offset) == day


def test_week_numbers_change_exactly_on_mondays():
    epoch = dt.date(1970, 1, 1)
    first = (dt.date(2026, 1, 1) - epoch).days
    for day in range(first, first + 400):
        is_monday = (epoch + dt.timedelta(days=day)).weekday() == 0
        assert (lv._week_id(day) != lv._week_id(day - 1)) == is_monday


def test_daily_candles_must_be_in_time_order():
    with pytest.raises(AnalysisError):
        prior_levels(list(reversed(series(WEEK_A))), utc(2026, 12, 9))


def test_the_report_names_every_value():
    got = prior_levels(series(WEEK_A, WEEK_B), utc(2026, 12, 9, 10)).as_dict()
    assert got == {"previous_day_high": 2070, "previous_day_low": 2035, "previous_week_high": 2050,
                   "previous_week_low": 1980, "day_candle_open": utc(2026, 12, 7, 22), "days_back": 1,
                   "week_candles": 5, "week_first_candle_open": utc(2026, 11, 29, 22)}


# ------------------------------------------------------------------ one vote per family
def ok(bias, score):
    return {"status": "ok", "bias": bias, "score": score}


NO_DATA = {"status": "insufficient_data", "bias": "insufficient_data", "score": None}


def test_the_weighted_view_by_hand():
    per = {"D1": ok("bullish", 1.0), "H4": ok("bullish", 2 / 3), "H1": ok("bearish", -2 / 3), "M15": ok("bullish", 2 / 3),
           "M5": NO_DATA}
    out = combine(per, MtfConfig())
    # M5 has no data, so its 0.10 is left out and the weights present sum to 0.90, not 1.0
    assert out["overall"]["timeframes_used"] == ["D1", "H4", "H1", "M15"]
    assert out["overall"]["score"] == approx((0.30 * 1 + 0.25 * 2 / 3 - 0.20 * 2 / 3 + 0.15 * 2 / 3) / 0.90)
    assert out["overall"]["bias"] == "bullish"
    assert out["overall"]["agreement"] == approx((0.30 + 0.25 + 0.15) / 0.90)       # D1, H4 and M15 side with the verdict
    # H1 is against all three of the others; D1 against H1 is a higher timeframe against a lower one
    assert [(c["higher"], c["lower"], c["higher_bias"], c["lower_bias"]) for c in out["conflicts"]] == [
        ("D1", "H1", "bullish", "bearish"), ("H4", "H1", "bullish", "bearish"), ("H1", "M15", "bearish", "bullish")]
    assert out["aligned"] is False


def test_timeframes_that_agree_are_aligned():
    out = combine({"D1": ok("bearish", -1.0), "H4": ok("bearish", -2 / 3), "H1": ok("bearish", -1.0)}, MtfConfig())
    assert out["overall"]["bias"] == "bearish" and out["overall"]["agreement"] == 1.0
    assert out["conflicts"] == [] and out["aligned"] is True


def test_opposite_timeframes_cancel_to_neutral():
    out = combine({"D1": ok("bullish", 2 / 3), "H1": ok("bearish", -2 / 3)}, MtfConfig(weights={"D1": 1, "H1": 1}))
    assert out["overall"]["bias"] == "neutral" and out["overall"]["agreement"] is None
    assert out["overall"]["score"] == approx(0.0)
    assert len(out["conflicts"]) == 1 and out["aligned"] is False


def test_one_timeframe_alone_is_never_called_aligned():
    out = combine({"D1": ok("bullish", 1.0)}, MtfConfig())
    assert out["overall"]["bias"] == "bullish" and out["aligned"] is False and out["conflicts"] == []


def test_the_overall_view_takes_a_side_at_exactly_the_threshold():
    # scores 0.5 and 0.25 with equal weights average to 0.375 exactly (all three are exact in binary)
    cfg = MtfConfig(weights={"D1": 1, "H1": 1}, bias_threshold=0.375)
    up = combine({"D1": ok("bullish", 0.5), "H1": ok("bullish", 0.25)}, cfg)["overall"]
    assert up["score"] == 0.375 and up["bias"] == "bullish"
    down = combine({"D1": ok("bearish", -0.5), "H1": ok("bearish", -0.25)}, cfg)["overall"]
    assert down["score"] == -0.375 and down["bias"] == "bearish"
    stricter = MtfConfig(weights={"D1": 1, "H1": 1}, bias_threshold=0.4)
    assert combine({"D1": ok("bullish", 0.5), "H1": ok("bullish", 0.25)}, stricter)["overall"]["bias"] == "neutral"


def test_a_neutral_timeframe_disagrees_with_nobody():
    out = combine({"D1": ok("bullish", 1.0), "H4": ok("neutral", 0.0), "H1": ok("bullish", 2 / 3)}, MtfConfig())
    assert out["conflicts"] == [] and out["aligned"] is True       # D1 and H1 agree and H4 has no direction to oppose
    out = combine({"D1": ok("bullish", 1.0), "H4": ok("neutral", 0.0)}, MtfConfig())
    assert out["conflicts"] == [] and out["aligned"] is False      # but one direction alone is not alignment


def test_no_usable_timeframe_means_no_verdict():
    out = combine({"D1": NO_DATA, "H4": NO_DATA}, MtfConfig())
    assert out["overall"] == {"bias": "insufficient_data", "score": None, "agreement": None, "timeframes_used": []}
    assert out["conflicts"] == [] and out["aligned"] is False


def test_the_weights_change_the_answer_and_only_their_ratio_matters():
    per = {"D1": ok("bullish", 1.0), "H1": ok("bearish", -1.0)}
    heavy_d1 = combine(per, MtfConfig(weights={"D1": 3, "H1": 1}))["overall"]
    heavy_h1 = combine(per, MtfConfig(weights={"D1": 1, "H1": 3}))["overall"]
    assert heavy_d1["score"] == approx(0.5) and heavy_d1["bias"] == "bullish"
    assert heavy_h1["score"] == approx(-0.5) and heavy_h1["bias"] == "bearish"
    assert combine(per, MtfConfig(weights={"D1": 30, "H1": 10}))["overall"]["score"] == approx(0.5)


def snap(close=100.0, e20=None, e50=None, hist=None, rsi=None, k=None, d=None, state=None, trend=None):
    return {"close": close,
            "indicators": {"ema": {"20": e20, "50": e50}, "macd": {"histogram": hist}, "rsi": rsi,
                           "stochastic": {"k": k, "d": d}},
            "structure": {"state": state, "trend": trend}}


@pytest.mark.parametrize("close, e20, e50, expected", [
    (100, 99, 98, 1), (100, 101, 102, -1), (100, 99, 100, 0), (100, 101, 99, 0), (100, 100, 99, 0), (99, 99, 98, 0)])
def test_the_ema_stack_needs_price_and_both_averages_in_order(close, e20, e50, expected):
    assert family_votes(snap(close=close, e20=e20, e50=e50))["trend"]["members"] == {"ema_stack": expected}


def test_a_family_votes_only_when_its_members_agree():
    def trend(**kw): return family_votes(snap(**kw))["trend"]
    assert trend(close=100, e20=99, e50=98, hist=0.5)["vote"] == 1
    assert trend(close=100, e20=99, e50=98, hist=-0.5)["vote"] == 0        # the two disagree
    assert trend(close=100, e20=99, e50=98)["vote"] == 1                   # only the stack could be computed
    assert trend(hist=-0.5) == {"vote": -1, "members": {"macd": -1}}
    assert trend(hist=0.0)["vote"] == 0
    assert trend() == {"vote": None, "members": {}}


@pytest.mark.parametrize("rsi, expected", [(55.01, 1), (55.0, 0), (50, 0), (45.0, 0), (44.99, -1)])
def test_rsi_votes_only_beyond_55_and_45(rsi, expected):
    assert family_votes(snap(rsi=rsi))["momentum"]["members"] == {"rsi": expected}


def test_momentum_agrees_across_rsi_and_stochastic():
    def momentum(**kw): return family_votes(snap(**kw))["momentum"]
    assert momentum(rsi=60, k=60, d=50)["vote"] == 1
    assert momentum(rsi=60, k=40, d=50)["vote"] == 0
    assert momentum(rsi=40, k=40, d=50)["vote"] == -1
    assert momentum(k=50, d=50) == {"vote": 0, "members": {"stochastic": 0}}
    assert momentum(k=50, d=None)["members"] == {}                          # %D not available yet


def test_structure_agrees_across_the_swing_pattern_and_the_last_break():
    def structure(**kw): return family_votes(snap(**kw))["structure"]
    assert structure(state="bullish", trend="bullish")["vote"] == 1
    assert structure(state="bearish", trend="bearish")["vote"] == -1
    assert structure(state="consolidation", trend="bullish")["vote"] == 0
    assert structure(state="bullish", trend="bearish")["vote"] == 0
    assert structure(trend="bearish") == {"vote": -1, "members": {"last_break": -1}}


@pytest.mark.parametrize("votes, bias, score", [
    ((1, 1, 0), "bullish", 2 / 3), ((1, 0, 0), "neutral", 1 / 3), ((1, -1, 0), "neutral", 0.0),
    ((-1, -1, 0), "bearish", -2 / 3), ((1, 0, None), "bullish", 0.5), ((-1, 0, None), "bearish", -0.5),
    ((1, None, None), "insufficient_data", None), ((None, None, None), "insufficient_data", None)])
def test_bias_from_family_votes(votes, bias, score):
    families = {name: {"vote": v, "members": {}} for name, v in zip(("trend", "momentum", "structure"), votes)}
    got_bias, got_score = bias_of(families, MtfConfig())
    assert got_bias == bias
    if score is None:
        assert got_score is None
    else:
        assert got_score == approx(score)


def test_the_bias_settings_are_honoured():
    one = {"trend": {"vote": 1, "members": {}}, "momentum": {"vote": None, "members": {}},
           "structure": {"vote": None, "members": {}}}
    assert bias_of(one, MtfConfig(min_families=1)) == ("bullish", 1.0)
    half = {"trend": {"vote": 1, "members": {}}, "momentum": {"vote": 0, "members": {}},
            "structure": {"vote": None, "members": {}}}
    assert bias_of(half, MtfConfig(bias_threshold=0.5))[0] == "bullish"        # exactly at the threshold counts
    assert bias_of(half, MtfConfig(bias_threshold=0.51))[0] == "neutral"
    down = {"trend": {"vote": -1, "members": {}}, "momentum": {"vote": 0, "members": {}},
            "structure": {"vote": None, "members": {}}}
    assert bias_of(down, MtfConfig(bias_threshold=0.5))[0] == "bearish"        # and so does exactly minus the threshold
    assert bias_of(down, MtfConfig(bias_threshold=0.51))[0] == "neutral"


def test_agreeing_indicators_of_one_family_are_still_one_vote():
    # the EMA stack and MACD both say up, but both are built from the same closes; the other families are flat
    fams = family_votes(snap(close=100, e20=99, e50=98, hist=0.5, rsi=50, k=50, d=50, state="consolidation"))
    assert {name: f["vote"] for name, f in fams.items()} == {"trend": 1, "momentum": 0, "structure": 0}
    assert bias_of(fams, MtfConfig())[0] == "neutral"      # one vote in three, not two in four


def test_only_trend_momentum_and_structure_vote_and_the_others_never_do():
    fams = family_votes(analyze(walk(300, seed=3, step=300), AnalysisConfig(), 300).at())
    assert set(fams) == {"trend", "momentum", "structure"}
    assert {m for f in fams.values() for m in f["members"]} == {"ema_stack", "macd", "rsi", "stochastic",
                                                                "swing_pattern", "last_break"}


# ------------------------------------------------------------------ the setup: a sweep on M15 confirmed on M5
CFG1 = AnalysisConfig(swing_strength=1)
FLAT = (10, 10.5, 9.5, 10)


def m15_up():       # sweeps the low at 8.0 on its fourth bar: a bullish setup
    return mirror(ohlc(SWEEP_ROWS, step=900))


def m15_down():     # sweeps the high at 12.0 on its fourth bar: a bearish setup
    return ohlc(SWEEP_ROWS, step=900)


def m5_up(lead):    # breaks up through 12.6 on bar lead+5, which opens at T0 + (lead+5) * 300
    return ohlc([FLAT] * lead + SWEEP_ROWS, step=300)


def m5_down(lead):  # the same turned upside down: breaks down through 7.4
    return mirror(m5_up(lead))


def setup_of(m15, m5, **kw):
    frames = {}
    if m15 is not None:
        frames["M15"] = m15
    if m5 is not None:
        frames["M5"] = m5
    return mtf_report(frames, CFG1, MtfConfig(**kw))["setup"]


def test_a_sweep_of_lows_on_m15_is_confirmed_by_a_later_up_break_on_m5():
    setup = setup_of(m15_up(), m5_up(7))
    assert setup["status"] == "confirmed" and setup["direction"] == "bullish"
    assert (setup["sweep"]["side"], setup["sweep"]["level"], setup["sweep"]["bars_ago"]) == ("low", 8.0, 2)
    assert setup["sweep"]["time"] == T0 + 3 * 900
    # the M5 candle that breaks opens at T0 + 12 * 300 = T0 + 3600, exactly when the M15 sweep candle closes
    assert setup["confirmation"] == {"kind": "BOS", "direction": "up", "time": T0 + 12 * 300, "level": 12.6}


def test_a_candle_that_opened_before_the_sweep_candle_closed_does_not_confirm_it():
    setup = setup_of(m15_up(), m5_up(6))        # breaks on bar 11, which opens at T0 + 3300 and closes at T0 + 3600
    assert setup["status"] == "awaiting_confirmation" and setup["confirmation"] is None
    assert setup["direction"] == "bullish"


def test_a_candle_that_straddles_the_close_of_the_sweep_candle_does_not_confirm_it():
    # the breaking candle opens at T0 + 3420 and closes at T0 + 3720: after the sweep candle's close at T0 + 3600, but it
    # began while the sweep candle was still forming, so it is not wholly later
    straddling = [Bar(b.time + 120, b.open, b.high, b.low, b.close, b.volume) for b in m5_up(6)]
    setup = setup_of(m15_up(), straddling)
    assert setup["status"] == "awaiting_confirmation" and setup["confirmation"] is None
    later = [Bar(b.time + 120, b.open, b.high, b.low, b.close, b.volume) for b in m5_up(7)]
    assert setup_of(m15_up(), later)["status"] == "confirmed"          # one candle later it is


def test_a_sweep_of_highs_is_confirmed_by_a_down_break():
    setup = setup_of(m15_down(), m5_down(7))
    assert setup["status"] == "confirmed" and setup["direction"] == "bearish"
    assert (setup["sweep"]["side"], setup["sweep"]["level"]) == ("high", 12.0)
    assert setup["confirmation"] == {"kind": "BOS", "direction": "down", "time": T0 + 12 * 300, "level": 7.4}


def test_a_break_the_wrong_way_does_not_confirm():
    setup = setup_of(m15_up(), m5_down(7))
    assert setup["status"] == "awaiting_confirmation" and setup["confirmation"] is None
    setup = setup_of(m15_down(), m5_up(7))
    assert setup["status"] == "awaiting_confirmation" and setup["confirmation"] is None


def test_without_confirmation_candles_the_setup_waits():
    setup = setup_of(m15_up(), None)
    assert setup["status"] == "awaiting_confirmation" and setup["direction"] == "bullish" and setup["confirmation"] is None


def test_without_setup_candles_there_is_no_setup_to_report():
    setup = setup_of(None, m5_up(7))
    assert setup["status"] == "unavailable" and setup["direction"] is None and setup["sweep"] is None


def test_no_sweep_means_no_setup():
    setup = setup_of(ohlc([FLAT] * 10, step=900), m5_up(7))
    assert setup["status"] == "none" and setup["direction"] is None and setup["sweep"] is None


def test_the_sweep_must_be_recent_enough():
    # the sweep is on bar 3 of 6, so it is 2 bars old: a window of 2 bars does not reach it and a window of 3 does
    assert setup_of(m15_up(), m5_up(7), setup_lookback_bars=2)["status"] == "none"
    assert setup_of(m15_up(), m5_up(7), setup_lookback_bars=3)["status"] == "confirmed"


def test_the_latest_sweep_in_the_window_decides_the_direction():
    sweeps = [Sweep("high", 4, 12.0, 1, 0.5, 1, False), Sweep("low", 8, 8.0, 2, 0.4, 1, False)]
    stub = SimpleNamespace(bars=ohlc([FLAT] * 10, step=900), structure=SimpleNamespace(sweeps=sweeps, breaks=[]))
    setup = mtf._setup({"M15": stub}, MtfConfig())
    assert setup["direction"] == "bullish" and setup["sweep"]["side"] == "low" and setup["sweep"]["bars_ago"] == 1


@pytest.mark.parametrize("bias, setup, code", [
    ("insufficient_data", {"status": "confirmed", "direction": "bullish"}, "insufficient_data"),
    ("bullish", {"status": "unavailable"}, "bias_only"),
    ("bullish", {"status": "none"}, "no_setup"),
    ("bullish", {"status": "confirmed", "direction": "bullish"}, "setup_with_bias_confirmed"),
    ("bullish", {"status": "awaiting_confirmation", "direction": "bullish"}, "setup_with_bias_awaiting"),
    ("neutral", {"status": "confirmed", "direction": "bearish"}, "setup_neutral_bias_confirmed"),
    ("neutral", {"status": "awaiting_confirmation", "direction": "bullish"}, "setup_neutral_bias_awaiting"),
    ("bearish", {"status": "confirmed", "direction": "bullish"}, "setup_against_bias_confirmed"),
    ("bullish", {"status": "awaiting_confirmation", "direction": "bearish"}, "setup_against_bias_awaiting")])
def test_the_assessment_comes_from_a_fixed_template(bias, setup, code):
    assert mtf._assessment({"bias": bias}, setup, MtfConfig())["code"] == code


def test_the_assessment_wording():
    cfg = MtfConfig()
    def text(bias, setup): return mtf._assessment({"bias": bias}, setup, cfg)["text"]
    assert text("insufficient_data", {"status": "none"}) == "Not enough stored candles to judge a bias."
    assert text("bullish", {"status": "unavailable"}) == "Overall bias is bullish. There are no M15 candles to look for a setup."
    assert text("bullish", {"status": "none"}) == "Overall bias is bullish. No liquidity sweep on M15 in the last 12 bars."
    assert text("bullish", {"status": "confirmed", "direction": "bullish"}) == \
        "Potential bullish setup in line with the bullish overall bias, confirmed on M5."
    assert text("neutral", {"status": "awaiting_confirmation", "direction": "bearish"}) == \
        "Potential bearish setup while the overall bias is neutral, not yet confirmed on M5."
    assert text("bearish", {"status": "awaiting_confirmation", "direction": "bullish"}) == \
        "Potential bullish setup against the bearish overall bias, not yet confirmed on M5."


# ------------------------------------------------------------------ the whole report
def test_too_little_data_is_reported_as_too_little_data():
    rep = mtf_report({"M15": m15_up(), "M5": m5_up(7)}, CFG1)
    assert rep["overall"] == {"bias": "insufficient_data", "score": None, "agreement": None, "timeframes_used": []}
    assert rep["assessment"]["code"] == "insufficient_data"
    assert rep["setup"]["status"] == "confirmed"                  # the setup is its own measurement and is still reported
    assert [rep["timeframes"][tf]["status"] for tf in ("D1", "H4", "H1", "M15", "M5")] == ["insufficient_data"] * 5
    assert rep["timeframes"]["D1"]["reason"] == "no candles stored for this timeframe"
    assert rep["timeframes"]["M15"]["reason"] == "fewer than 2 families could vote (6 bars)"
    assert rep["warnings"] == ["D1: no candles stored", "H4: no candles stored", "H1: no candles stored"]
    assert rep["levels"] is None and rep["aligned"] is False and rep["conflicts"] == []
    assert rep["as_of"] == T0 + 6 * 900                           # the newest close of any timeframe
    json.dumps(rep, allow_nan=False)


def walks():
    return {tf: walk(300, seed=i + 1, start=2000.0, step=STEP_SECONDS[tf], spread=5.0, wick=3.0)
            for i, tf in enumerate(("D1", "H4", "H1", "M15", "M5"))}


def test_a_full_report_is_consistent_with_its_parts():
    rep = mtf_report(walks())
    assert list(rep["timeframes"]) == ["D1", "H4", "H1", "M15", "M5"]
    assert [t["role"] for t in rep["timeframes"].values()] == [
        "overall direction", "major structure and price zones", "intraday bias", "setup identification", "entry confirmation"]
    assert all(t["status"] == "ok" for t in rep["timeframes"].values())
    assert rep["overall"]["timeframes_used"] == ["D1", "H4", "H1", "M15", "M5"]
    scores = {tf: t["score"] for tf, t in rep["timeframes"].items()}
    assert rep["overall"]["score"] == approx(sum(DEFAULT_WEIGHTS[tf] * s for tf, s in scores.items()) / sum(DEFAULT_WEIGHTS.values()))
    again = combine(rep["timeframes"], MtfConfig())
    assert (rep["overall"], rep["conflicts"], rep["aligned"]) == (again["overall"], again["conflicts"], again["aligned"])
    for t in rep["timeframes"].values():
        assert (t["bias"], t["score"]) == bias_of(t["families"], MtfConfig())
        assert t["trend_strength"]["trending"] == (t["trend_strength"]["adx"] >= 25)
        assert t["premium_discount"] in ("premium", "discount", "equilibrium", None)
    assert rep["levels"]["previous_day_high"] is not None and rep["levels"]["week_candles"] >= 1
    assert rep["parameters"]["weights"] == DEFAULT_WEIGHTS
    assert rep == mtf_report(walks())                              # nothing hidden: the same input gives the same report
    json.dumps(rep, allow_nan=False)


def test_the_weights_are_configurable():
    rep = mtf_report(walks(), mtf=MtfConfig(weights={"D1": 3.0, "H1": 1.0}))
    assert list(rep["timeframes"]) == ["D1", "H1"]
    s = {tf: t["score"] for tf, t in rep["timeframes"].items()}
    assert rep["overall"]["score"] == approx((3 * s["D1"] + s["H1"]) / 4)
    assert rep["parameters"]["weights"] == {"D1": 3.0, "H1": 1.0}
    assert [t["weight"] for t in rep["timeframes"].values()] == [3.0, 1.0]
    assert rep["setup"]["status"] != "unavailable"                 # M15 and M5 carry no weight but still feed the setup


def test_a_missing_timeframe_is_left_out_of_the_weights_not_filled_in():
    frames = walks()
    del frames["H4"]
    rep = mtf_report(frames)
    assert rep["timeframes"]["H4"]["status"] == "insufficient_data" and rep["timeframes"]["H4"]["score"] is None
    assert rep["overall"]["timeframes_used"] == ["D1", "H1", "M15", "M5"]
    assert rep["warnings"] == ["H4: no candles stored"]


# ------------------------------------------------------------------ settings
@pytest.mark.parametrize("kw", [
    {"weights": {}}, {"weights": {"W1": 1.0}}, {"weights": {"D1": 0}}, {"weights": {"D1": -1}},
    {"weights": {"D1": float("nan")}}, {"weights": {"D1": float("inf")}}, {"weights": {"D1": True}},
    {"weights": {"D1": "1"}}, {"setup_timeframe": "M2"}, {"confirm_timeframe": "M2"}, {"confirm_timeframe": "M15"},
    {"setup_timeframe": "M5", "confirm_timeframe": "M15"}, {"setup_lookback_bars": 0}, {"setup_lookback_bars": True},
    {"setup_lookback_bars": 1.5}, {"bias_threshold": 0}, {"bias_threshold": 1.01}, {"bias_threshold": float("nan")},
    {"bias_threshold": True}, {"min_families": 0}, {"min_families": 4}, {"min_families": True}])
def test_a_bad_multi_timeframe_setting_is_refused(kw):
    with pytest.raises(AnalysisError):
        MtfConfig(**kw)


def test_good_boundary_settings_are_accepted():
    MtfConfig(bias_threshold=1, min_families=1, setup_lookback_bars=1, weights={"M1": 0.001})
    MtfConfig(setup_timeframe="H1", confirm_timeframe="M30")


def test_weights_can_be_written_as_text():
    assert parse_weights("D1:0.3,H4:0.25") == {"D1": 0.3, "H4": 0.25}
    assert parse_weights(" d1 : 0.3 , h4:0.25 ,") == {"D1": 0.3, "H4": 0.25}
    assert parse_weights("D1:0.30,H4:0.25,H1:0.20,M15:0.15,M5:0.10") == DEFAULT_WEIGHTS


@pytest.mark.parametrize("text", ["", " , ", "D1", "D1:", "D1:abc", "W1:1", "D1:0", "D1:-1", "D1:nan", "D1:1,D1:2",
                                  "D1:1:2", ":1"])
def test_bad_weight_text_is_refused(text):
    with pytest.raises(AnalysisError):
        parse_weights(text)
