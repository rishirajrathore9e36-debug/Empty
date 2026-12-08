"""The engine puts the indicator functions, the structure rules and the regime into one Analysis. Those pieces are
tested on their own; these tests check the wiring: that every number in a snapshot is the series value at the bar
asked about and uses the setting it is meant to, that structure and the regime run on Wilder's ATR, and what the
engine refuses."""
from dataclasses import asdict

import pytest

from analysis_helpers import garbage, walk
from goldterm.analysis import AnalysisConfig, AnalysisError, analyze
from goldterm.analysis import indicators as ind
from goldterm.analysis import regime, structure

# every period different from every other, so that a setting wired into the wrong indicator changes a number
ODD = AnalysisConfig(ema_periods=(5, 8), rsi_period=6, macd=(3, 7, 4), atr_period=5, bollinger_period=9,
                     bollinger_k=1.5, stochastic=(6, 2, 3), adx_period=4)


def test_every_snapshot_value_is_the_series_value_at_that_bar_made_with_its_own_setting():
    bars = walk(300, seed=5, start=2000.0, step=300, spread=5.0, wick=3.0)
    closes = [b.close for b in bars]
    a = analyze(bars, ODD, 300)
    macd = ind.macd(closes, 3, 7, 4)
    boll = ind.bollinger(closes, 9, 1.5)
    stoch = ind.stochastic(bars, 6, 2, 3)
    adx = ind.adx(bars, 4)
    wilder, simple, rsi, vwap = ind.atr(bars, 5), ind.atr_sma(bars, 5), ind.rsi(closes, 6), ind.vwap(bars)
    for t in (14, 50, 120, 250, 299):
        s = a.at(t)["indicators"]
        assert s["ema"] == {"5": ind.ema(closes, 5)[t], "8": ind.ema(closes, 8)[t]}
        assert s["rsi"] == rsi[t]
        assert s["macd"] == {"macd": macd.macd[t], "signal": macd.signal[t], "histogram": macd.histogram[t]}
        assert s["atr"] == {"wilder": wilder[t], "sma": simple[t]}
        assert s["bollinger"] == {"middle": boll.middle[t], "upper": boll.upper[t], "lower": boll.lower[t],
                                  "percent_b": boll.percent_b[t], "bandwidth": boll.bandwidth[t]}
        assert s["stochastic"] == {"k": stoch.k[t], "d": stoch.d[t]}
        assert s["adx"] == {"adx": adx.adx[t], "plus_di": adx.plus_di[t], "minus_di": adx.minus_di[t]}
        assert s["vwap"]["value"] == vwap[t]
    # the pairs that are easy to swap really differ at the bar looked at, so the checks above mean something
    s = a.at(250)["indicators"]
    assert s["atr"]["wilder"] != s["atr"]["sma"] and s["stochastic"]["k"] != s["stochastic"]["d"]
    assert s["adx"]["plus_di"] != s["adx"]["minus_di"] and s["macd"]["macd"] != s["macd"]["signal"]
    assert s["bollinger"]["upper"] != s["bollinger"]["lower"] and s["ema"]["5"] != s["ema"]["8"]
    assert a.at()["parameters"] == asdict(ODD)


def test_a_snapshot_says_how_many_bars_it_used_and_when_its_bar_closed():
    bars = walk(60, seed=1, step=300)
    a = analyze(bars, AnalysisConfig(), 300)
    s = a.at(10)
    assert s["bars_used"] == 11 and s["close"] == bars[10].close
    assert s["as_of"] == {"index": 10, "time": bars[10].time, "close_time": bars[10].time + 300}
    assert a.at()["as_of"]["index"] == 59 and a.at()["bars_used"] == 60
    assert analyze(bars, AnalysisConfig()).at(10)["as_of"]["close_time"] is None      # no timeframe length given


@pytest.mark.parametrize("t", [20, 21, -1, 10 ** 9, True, False, 1.0, "3"])
def test_a_bar_that_does_not_exist_is_refused(t):
    with pytest.raises(AnalysisError):
        analyze(walk(20, seed=1), AnalysisConfig(), 300).at(t)


def test_there_is_nothing_to_report_without_bars():
    with pytest.raises(AnalysisError):
        analyze([], AnalysisConfig(), 300).at()


@pytest.mark.parametrize("step", [0, -60, True, 1.5, "60"])
def test_the_timeframe_length_must_be_a_positive_whole_number(step):
    with pytest.raises(AnalysisError):
        analyze(walk(5), AnalysisConfig(), step)


@pytest.mark.parametrize("step, applicable", [(60, True), (300, True), (900, True), (3600, True),
                                              (14400, False), (86400, False), (None, False)])
def test_vwap_is_reported_for_one_hour_bars_and_shorter_only(step, applicable):
    v = analyze(walk(30, seed=2, step=300), AnalysisConfig(), step).at()["indicators"]["vwap"]
    assert v["applicable"] is applicable
    assert (v["value"] is not None) is applicable
    assert (v["basis"] is not None) is applicable


def test_structure_and_regime_run_on_wilders_atr_not_the_simple_mean():
    bars = walk(400, seed=1, step=300)
    cfg = AnalysisConfig(fvg_min_atr=0.3, eq_tolerance_atr=0.3, vol_mean_window=10)
    a = analyze(bars, cfg, 300)
    wilder, simple = ind.atr(bars, cfg.atr_period), ind.atr_sma(bars, cfg.atr_period)
    assert a.structure == structure.analyze_structure(bars, cfg, wilder)
    assert a.regime == regime.analyze_regime(bars, cfg, wilder)
    # the two kinds of average give different answers on this path, so the equalities above are not a coincidence
    assert a.structure != structure.analyze_structure(bars, cfg, simple)
    assert a.regime != regime.analyze_regime(bars, cfg, simple)


# ------------------------------------------------------------------ the chart overlay
def sample(seed=5, n=300):
    return walk(n, seed=seed, start=2000.0, step=900, spread=5.0, wick=3.0)


def test_the_overlay_lines_are_the_series_the_snapshot_reads():
    bars = sample()
    closes = [b.close for b in bars]
    a = analyze(bars, ODD, 900)
    o = a.overlay()
    assert o["times"] == [b.time for b in bars]
    assert list(o["ema"]) == ["5", "8"]
    assert o["ema"]["5"] == ind.ema(closes, 5) and o["ema"]["8"] == ind.ema(closes, 8)
    assert o["ema"]["5"][:4] == [None] * 4 and o["ema"]["5"][4] is not None      # warm-up is empty, not filled in
    for t in (10, 150, 299):
        assert a.at(t)["indicators"]["ema"]["8"] == o["ema"]["8"][t]


def test_every_overlay_event_sits_on_the_bar_it_describes():
    cfg = AnalysisConfig()
    bars = sample()
    o = analyze(bars, cfg, 900).overlay()
    by_time = {b.time: b for b in bars}
    assert len(o["swings"]) > 10 and len(o["breaks"]) > 5 and len(o["sweeps"]) > 5     # there is something to check
    for s in o["swings"]:
        bar = by_time[s["time"]]
        assert s["price"] == (bar.high if s["kind"] == "high" else bar.low)
        assert s["confirmed_time"] - s["time"] == cfg.swing_strength * 900      # known only this many bars later
    swing_price = {(s["kind"], s["time"]): s["price"] for s in o["swings"]}
    for b in o["breaks"]:
        close = by_time[b["time"]].close
        kind = "high" if b["direction"] == "up" else "low"
        assert swing_price[(kind, b["swing_time"])] == b["level"]
        assert b["swing_time"] < b["time"]
        assert close > b["level"] if b["direction"] == "up" else close < b["level"]
    for s in o["sweeps"]:
        bar = by_time[s["time"]]
        if s["side"] == "high":
            assert bar.high > s["level"] and bar.close <= s["level"]
        else:
            assert bar.low < s["level"] and bar.close >= s["level"]


def test_the_overlay_dealing_range_and_equal_levels_are_what_the_snapshot_reports():
    a = analyze(sample(seed=1), AnalysisConfig(eq_tolerance_atr=1.5), 900)
    known = a.at()["structure"]
    o = a.overlay()
    assert known["dealing_range"] is not None and len(known["equal_levels"]) > 1       # both exist in this series
    d = known["dealing_range"]
    assert o["dealing_range"] == {"high": d["high"], "low": d["low"], "equilibrium": d["equilibrium"], "zone": d["zone"]}
    assert o["equal_levels"] == [{"side": e["side"], "level": e["level"]} for e in known["equal_levels"]]


def test_an_overlay_with_no_dealing_range_says_so():
    a = analyze(walk(3, seed=1, start=2000.0, step=900), AnalysisConfig(), 900)
    assert a.overlay()["dealing_range"] is None and a.overlay()["equal_levels"] == []


def test_an_overlay_needs_bars():
    with pytest.raises(AnalysisError):
        analyze([], AnalysisConfig(), 900).overlay()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_garbage_after_a_cut_changes_nothing_the_overlay_knew_at_the_cut(seed):
    cfg, cut = AnalysisConfig(), 180
    bars = sample(seed=seed)
    cut_time = bars[cut].time
    clean = analyze(bars, cfg, 900).overlay()
    future = garbage(len(bars) - cut - 1, cut_time + 900, 900, seed * 100)
    dirty = analyze(bars[: cut + 1] + future, cfg, 900).overlay()
    assert clean["times"][: cut + 1] == dirty["times"][: cut + 1]
    for period in clean["ema"]:
        assert clean["ema"][period][: cut + 1] == dirty["ema"][period][: cut + 1]
    known = lambda events: [e for e in events if e.get("confirmed_time", e["time"]) <= cut_time]   # noqa: E731
    for key in ("swings", "breaks", "sweeps"):
        assert known(clean[key]), key                                       # the comparison is not empty
        assert known(clean[key]) == known(dirty[key]), key
