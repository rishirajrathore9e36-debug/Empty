"""No look-ahead. Everything the analysis reports about bar t must be computable from bars 0..t alone.

Three checks, each independent of how the rules are written:
  poison   replace every bar after a cut with wild garbage; no report at or before the cut may move
  prefix   analyse only bars 0..t; the report at t must equal the one from the full series
  teeth    deliberately leaky versions of a structure rule, an indicator and the regime are run through the same
           harness, which must catch each one (a check that cannot fail proves nothing)
Then purity: the package imports only the standard library, never changes its input and hands back copies."""
import ast
from pathlib import Path

import pytest

from analysis_helpers import CALM_WILD, T0, garbage, vol_walk, walk
from goldterm.analysis import AnalysisConfig, Bar, analyze, prior_levels
from goldterm.analysis import indicators as ind
from goldterm.analysis import regime as rg
from goldterm.analysis import structure as st

STEP = 300
N = 600
CONFIGS = {
    "default": AnalysisConfig(),
    "k1": AnalysisConfig(swing_strength=1, atr_period=5, fvg_min_atr=0.0, eq_tolerance_atr=0.3, breakout_window=5,
                         breakout_fail_bars=3, vol_mean_window=10, recent_bars=20),
    "k2": AnalysisConfig(swing_strength=2, atr_period=7, fvg_min_atr=0.2, eq_tolerance_atr=0.25, breakout_window=8,
                         breakout_fail_bars=2, vol_mean_window=20),
    "k4": AnalysisConfig(swing_strength=4, atr_period=14, fvg_min_atr=0.0, eq_tolerance_atr=0.15, breakout_window=12,
                         breakout_fail_bars=5, vol_mean_window=30, ema_periods=(5, 13, 34), rsi_period=7,
                         macd=(5, 13, 4), bollinger_period=10, stochastic=(5, 2, 2), adx_period=7),
}
# cuts at the very start, at ordinary places, and either side of the two day boundaries (bars 288 and 576 at 5 minutes)
CUTS = (0, 1, 2, 3, 10, 50, 119, 120, 137, 200, 287, 288, 289, 400, 575, 576, 598)
LEAK_CUTS = (60, 100, 137, 200, 288, 350, 400, 450, 575)


def series(seed, kind="vol"):
    if kind == "plain":
        return walk(N, seed=seed, start=1000.0, step=STEP, spread=3.0, wick=2.0)
    return vol_walk(CALM_WILD, seed=seed, step=STEP)


def first_difference(a, b, path="at"):
    """Where two reports first differ, as a readable path, or None when they are identical."""
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys(), key=str):
            if key not in a or key not in b:
                return "%s.%s exists on one side only" % (path, key)
            found = first_difference(a[key], b[key], "%s.%s" % (path, key))
            if found:
                return found
        return None
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            return "%s has %d items against %d" % (path, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            found = first_difference(x, y, "%s[%d]" % (path, i))
            if found:
                return found
        return None
    return None if a == b else "%s: %r != %r" % (path, a, b)


def leak(bars, cfg, cuts, seed=0):
    """The first place where garbage after a cut changes a report at or before it, or None. Every bar up to the
    cut is compared, not a sample."""
    real = analyze(bars, cfg, STEP)
    reports = [real.at(t) for t in range(len(bars))]
    for cut in cuts:
        if cut >= len(bars) - 1:
            continue
        future = garbage(len(bars) - cut - 1, bars[cut].time + STEP, STEP, seed=seed + cut)
        fake = analyze(bars[:cut + 1] + future, cfg, STEP)
        for t in range(cut + 1):
            now = fake.at(t)
            if now != reports[t]:           # plain equality is fast; the readable path is only built on a difference
                return "cut %d, bar %d: %s" % (cut, t, first_difference(reports[t], now))
    return None


# ------------------------------------------------------------------ poison
@pytest.mark.parametrize("kind", ["vol", "plain"])
@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("name", list(CONFIGS))
def test_garbage_after_a_cut_changes_nothing_at_or_before_it(name, seed, kind):
    assert leak(series(seed, kind), CONFIGS[name], CUTS, seed=seed * 1000) is None


def categories(report):
    """Which kinds of output a report contains, so the checks can prove they looked at all of them."""
    i, s, r = report["indicators"], report["structure"], report["regime"]
    found = set()
    if all(v is not None for v in i["ema"].values()): found.add("ema")
    if i["rsi"] is not None: found.add("rsi")
    if i["macd"]["histogram"] is not None: found.add("macd")
    if i["atr"]["wilder"] is not None and i["atr"]["sma"] is not None: found.add("atr")
    if i["bollinger"]["percent_b"] is not None: found.add("bollinger")
    if i["stochastic"]["d"] is not None: found.add("stochastic")
    if i["adx"]["adx"] is not None: found.add("adx")
    if i["vwap"]["value"] is not None: found.add("vwap")
    if s["last_swing_high"]: found.add("swing_high")
    if s["last_swing_low"]: found.add("swing_low")
    found.update({"bos": "bos", "choch": "choch"}[b["kind"].lower()] for b in s["recent_breaks"])
    if s["open_fair_value_gaps"]: found.add("gap")
    if any(g["touched"] for g in s["open_fair_value_gaps"]): found.add("gap_touched")
    if s["open_order_blocks"]: found.add("block")
    if any(o["touched"] for o in s["open_order_blocks"]): found.add("block_touched")
    if s["recent_sweeps"]: found.add("sweep")
    if any(w["of_equal_level"] for w in s["recent_sweeps"]): found.add("equal_sweep")
    if s["equal_levels"]: found.add("equal_level")
    if s["dealing_range"]: found.add(s["dealing_range"]["zone"])
    if s["state"]: found.add("state_" + s["state"])
    if r["breakout"]: found.add("breakout")
    if r["failed_breakout"]: found.add("failed_breakout")
    if r["volatility"]: found.add(r["volatility"])
    return found


EVERYTHING = {"ema", "rsi", "macd", "atr", "bollinger", "stochastic", "adx", "vwap", "swing_high", "swing_low", "bos",
              "choch", "gap", "gap_touched", "block", "block_touched", "sweep", "equal_sweep", "equal_level", "premium",
              "discount", "state_bullish", "state_bearish", "state_consolidation", "breakout", "failed_breakout",
              "expansion", "contraction", "normal"}


@pytest.mark.parametrize("name", list(CONFIGS))
def test_the_data_exercises_every_kind_of_output(name):
    seen = set()
    for seed in (1, 2, 3):
        a = analyze(series(seed), CONFIGS[name], STEP)
        for t in range(N):
            seen |= categories(a.at(t))
    assert EVERYTHING <= seen, sorted(EVERYTHING - seen)


# ------------------------------------------------------------------ prefix
@pytest.mark.parametrize("seed", [1, 2])
@pytest.mark.parametrize("name", list(CONFIGS))
def test_a_report_does_not_need_the_bars_after_it(name, seed):
    cfg, bars = CONFIGS[name], series(seed)
    full = analyze(bars, cfg, STEP)
    for t in list(range(40)) + list(range(40, N, 13)) + [N - 1]:
        want, got = full.at(t), analyze(bars[:t + 1], cfg, STEP).at(t)
        assert want == got, (name, seed, t, first_difference(want, got))


# ------------------------------------------------------------------ the check has teeth
def test_the_check_catches_a_swing_used_before_it_is_confirmed(monkeypatch):
    real = st.find_swings
    monkeypatch.setattr(st, "find_swings",
                        lambda bars, k: [st.Swing(s.kind, s.index, s.price, s.index) for s in real(bars, k)])
    found = leak(series(1), CONFIGS["k2"], LEAK_CUTS)
    assert found is not None and "structure" in found


def test_the_check_catches_an_indicator_that_peeks_one_bar_ahead(monkeypatch):
    real = ind.rsi
    monkeypatch.setattr(ind, "rsi", lambda closes, n: real(closes, n)[1:] + [None])
    found = leak(series(1), CONFIGS["k2"], LEAK_CUTS)
    assert found is not None and "rsi" in found


def test_the_check_catches_a_failed_breakout_that_is_stamped_on_the_breakout_bar(monkeypatch):
    real = rg.analyze_regime

    def early(bars, cfg, atr):
        res = real(bars, cfg, atr)
        res.failed = [rg.FailedBreakout(f.direction, f.breakout_index, f.breakout_index, f.level) for f in res.failed]
        return res

    monkeypatch.setattr(rg, "analyze_regime", early)
    found = leak(series(1), CONFIGS["k1"], LEAK_CUTS)
    assert found is not None and "regime" in found


def test_the_check_catches_a_gap_that_is_listed_before_it_forms(monkeypatch):
    real = st.analyze_structure

    def early(bars, cfg, atr):
        res = real(bars, cfg, atr)
        for g in res.gaps:
            g.formed_at = max(0, g.formed_at - 1)      # known one bar before the bar that completes it
        return res

    monkeypatch.setattr(st, "analyze_structure", early)
    found = leak(series(1), CONFIGS["k1"], LEAK_CUTS)
    assert found is not None and "structure" in found


# ------------------------------------------------------------------ previous day and week levels
def test_levels_ignore_daily_candles_that_complete_after_as_of():
    daily = walk(40, seed=5, start=2000.0, step=86400)
    as_of = T0 + 25 * 86400 + 3600                  # candles 0..24 are complete; candle 25 is still being drawn
    wild = [Bar(b.time, 1e6, 2e6, 1.0, 5.0) for b in daily[25:]]
    known = prior_levels(daily, as_of)
    assert known.pdh is not None and known.pwh is not None
    assert prior_levels(daily[:25] + wild, as_of) == known
    assert prior_levels(daily[:25], as_of) == known


# ------------------------------------------------------------------ purity
ALLOWED_IMPORTS = {"__future__", "dataclasses", "math", "typing"}
FORBIDDEN_NAMES = {"open", "eval", "exec", "compile", "__import__"}     # no file access, no dynamic imports


def test_the_analysis_package_imports_only_the_standard_library_it_needs():
    root = Path(__file__).resolve().parents[1] / "goldterm" / "analysis"
    files = sorted(root.glob("*.py"))
    assert len(files) >= 8
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                # a bar's own `open` price is a field (a store or an attribute), only a use of open() would be a file
                assert node.id not in FORBIDDEN_NAMES, "%s uses %s" % (path.name, node.id)
                continue
            if isinstance(node, ast.Import):
                names = {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                assert node.level <= 1, "%s reaches outside the package" % path.name
                names = set() if node.level == 1 else {(node.module or "").split(".")[0]}
            else:
                continue
            assert names <= ALLOWED_IMPORTS, (path.name, sorted(names - ALLOWED_IMPORTS))


def test_analysis_leaves_its_input_alone_and_hands_back_copies():
    bars = series(4)
    before = list(bars)
    cfg = CONFIGS["k2"]
    a = analyze(bars, cfg, STEP)
    first = a.at(300)
    first["structure"]["recent_breaks"].append("junk")
    first["structure"]["open_fair_value_gaps"].clear()
    first["indicators"]["ema"]["9"] = -1.0
    first["parameters"]["swing_strength"] = 99
    assert bars == before
    assert first_difference(a.at(300), analyze(bars, cfg, STEP).at(300)) is None


def test_asking_about_bars_in_any_order_gives_the_same_answers():
    a = analyze(series(6), CONFIGS["k2"], STEP)
    forward = {t: a.at(t) for t in range(N)}
    backward = {t: a.at(t) for t in reversed(range(N))}
    assert forward == backward
    assert a.at() == a.at(N - 1)
