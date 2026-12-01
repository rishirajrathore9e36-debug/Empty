import math
import random
import shutil
import statistics

import pytest

from goldterm.legacy import loader, oracles
from goldterm.legacy.loader import LEGACY_FILES, LegacyError, PinMismatch, UnknownLegacyModule

REPO = loader.DEFAULT_ROOT


# ----------------------------------------------------------------- pins and loader
def test_every_legacy_script_is_listed_and_pinned():
    assert len(LEGACY_FILES) == 11
    assert set(loader.load_pins()["files"]) == set(LEGACY_FILES.values())


def test_the_pinned_scripts_are_the_files_in_the_repository_today():
    for rel, sha in loader.load_pins()["files"].items():
        assert loader.sha256_bytes((REPO / rel).read_bytes()) == sha, \
            "%s changed since it was audited; re-audit, then run terminal/scripts/pin_legacy.py" % rel


def test_a_modified_script_is_refused(tmp_path):
    rel = LEGACY_FILES["scanner"]
    copy = tmp_path / rel
    copy.parent.mkdir(parents=True)
    shutil.copy(REPO / rel, copy)
    assert callable(loader.load_legacy("scanner", root=tmp_path).rsi)      # identical bytes load
    copy.write_bytes(copy.read_bytes() + b"\n# tampered\n")
    with pytest.raises(PinMismatch):
        loader.load_legacy("scanner", root=tmp_path)


def test_only_listed_modules_can_be_loaded():
    for name in ("../../etc/passwd", "scanner ", "os", "", "terminal"):
        with pytest.raises(UnknownLegacyModule):
            loader.load_legacy(name)


def test_a_missing_script_is_a_legacy_error(tmp_path):
    with pytest.raises(LegacyError):
        loader.load_legacy("scanner", root=tmp_path)


def test_a_script_without_a_pin_is_refused():
    pins = loader.load_pins()
    pins = {**pins, "files": {k: v for k, v in pins["files"].items() if k != LEGACY_FILES["news"]}}
    with pytest.raises(PinMismatch):
        loader.load_legacy("news", pins=pins)


def test_all_eleven_scripts_load_through_the_pinned_loader():
    for name in LEGACY_FILES:
        assert loader.load_legacy(name).__file__.endswith(LEGACY_FILES[name])


# ----------------------------------------------------------------- RSI: legacy against an independent version
def wilder_rsi(closes, n=14):
    """Textbook Wilder RSI written from the definition, not from the legacy code."""
    if len(closes) < n + 1:
        return None
    deltas = [b - a for a, b in zip(closes, closes[1:])]
    avg_gain = sum(d for d in deltas[:n] if d > 0) / n
    avg_loss = sum(-d for d in deltas[:n] if d < 0) / n
    for d in deltas[n:]:
        avg_gain = (avg_gain * (n - 1) + max(d, 0.0)) / n
        avg_loss = (avg_loss * (n - 1) + max(-d, 0.0)) / n
    if avg_loss == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def test_legacy_rsi_matches_an_independent_wilder_rsi_on_random_walks():
    rng = random.Random(7)
    for length in range(15, 120, 3):
        closes = [1900.0]
        for _ in range(length - 1):
            closes.append(closes[-1] + rng.uniform(-4, 4))
        assert math.isclose(oracles.rsi_wilder(closes), wilder_rsi(closes), abs_tol=1e-9), length


def test_rsi_edge_cases():
    assert oracles.rsi_wilder(list(range(1, 40))) == 100.0                    # only gains
    assert oracles.rsi_wilder(list(range(40, 1, -1))) == 0.0                  # only losses
    assert oracles.rsi_wilder([1.0] * 5) is None                              # fewer than n + 1 closes
    assert wilder_rsi([1.0] * 5) is None


# ----------------------------------------------------------------- ATR: the legacy one is NOT Wilder's
def true_ranges(bars):
    out, prev_close = [], None
    for b in bars:
        tr = b["h"] - b["l"]
        if prev_close is not None:
            tr = max(tr, abs(b["h"] - prev_close), abs(b["l"] - prev_close))
        out.append(tr)
        prev_close = b["c"]
    return out


def wilder_atr(bars, n):
    trs = true_ranges(bars)
    atr = sum(trs[:n]) / n
    for tr in trs[n:]:
        atr = (atr * (n - 1) + tr) / n
    return atr


def random_bars(count, seed):
    rng, price, bars = random.Random(seed), 1900.0, []
    for _ in range(count):
        o = price
        c = o + rng.uniform(-5, 5)
        bars.append({"o": o, "h": max(o, c) + rng.uniform(0, 3), "l": min(o, c) - rng.uniform(0, 3), "c": c})
        price = c
    return bars


def test_legacy_atr_is_the_simple_mean_of_the_last_n_true_ranges():
    bars = random_bars(60, 3)
    value, used = oracles.atr_sma_true_range(bars, 14)
    assert used == 14
    assert math.isclose(value, statistics.mean(true_ranges(bars)[-14:]), abs_tol=1e-12)


def test_legacy_atr_differs_from_wilders_so_the_two_must_never_be_mixed():
    bars = random_bars(60, 3)
    legacy, _ = oracles.atr_sma_true_range(bars, 14)
    assert abs(legacy - wilder_atr(bars, 14)) > 1e-3


def test_legacy_atr_uses_all_bars_when_there_are_fewer_than_n():
    bars = random_bars(5, 1)
    value, used = oracles.atr_sma_true_range(bars, 14)
    assert used == 5 and math.isclose(value, statistics.mean(true_ranges(bars)), abs_tol=1e-12)


# ----------------------------------------------------------------- Time Machine simulator
def flat_pool(bar):
    return [[bar] for _ in range(oracles.session_bars())]


def run(pool, **kw):
    args = dict(entry=100.0, stop=95.0, target=102.9, k=10, last=77, replays=200, seed=1, window=0, side="buy")
    args.update(kw)
    return oracles.legacy_simulate(pool, **args)


def test_a_price_that_never_moves_reaches_neither_side():
    r = run(flat_pool((1.0, 1.0, 1.0, 1.0)))
    assert (r["p_target"], r["p_stop"], r["p_neither"]) == (0.0, 0.0, 1.0)
    assert r["avg_R"] == 0.0


def test_a_bar_that_reaches_the_target_first_is_a_target():
    r = run(flat_pool((1.0, 1.03, 0.999, 1.01)))
    assert (r["p_target"], r["p_stop"]) == (1.0, 0.0)
    assert r["r_at_target"] == 0.58 and r["avg_R"] == 0.58


def test_a_bar_touching_both_sides_counts_as_the_stop():
    r = run(flat_pool((1.0, 1.05, 0.9, 1.0)))
    assert (r["p_target"], r["p_stop"]) == (0.0, 1.0)
    assert r["avg_R"] == -1.0


def test_short_side_mirrors_the_rules():
    r = run(flat_pool((1.0, 1.001, 0.95, 0.96)), stop=105.0, target=97.0, side="sell")
    assert (r["p_target"], r["p_stop"]) == (1.0, 0.0) and r["r_at_target"] == 0.6


def test_same_seed_same_answer_and_the_probabilities_add_up():
    pool = flat_pool((1.0, 1.03, 0.999, 1.01))
    for slot in pool:
        slot.append((1.0, 1.001, 0.9, 0.95))                     # half the draws hit the stop
    a, b = run(pool, replays=2000, seed=5), run(pool, replays=2000, seed=5)
    assert {k: a[k] for k in ("p_target", "p_stop", "p_neither", "avg_R")} == \
           {k: b[k] for k in ("p_target", "p_stop", "p_neither", "avg_R")}
    assert 0.45 < a["p_target"] < 0.55 and 0.45 < a["p_stop"] < 0.55
    assert abs(a["p_target"] + a["p_stop"] + a["p_neither"] - 1.0) < 3e-4
