"""Market structure rules, each checked on a price path small enough to work out by hand. The comments
give the reasoning. A mirror-symmetry check on random data then confirms that the rules treat up and down
alike (flip every price upside down and every event must flip with it)."""
import pytest

from analysis_helpers import CALM_WILD, STEP, SWEEP_ROWS, T0, coarse, hl, mirror, ohlc, transform, vol_walk, walk
from goldterm.analysis import AnalysisConfig, Bar, analyze
from goldterm.analysis import indicators as ind
from goldterm.analysis import structure as st

approx = pytest.approx


def cfg(**kw):
    base = dict(swing_strength=1, atr_period=1, fvg_min_atr=0.0, eq_tolerance_atr=0.1)
    base.update(kw)
    return AnalysisConfig(**base)


def run(bars, **kw):
    c = cfg(**kw)
    return st.analyze_structure(bars, c, ind.atr(bars, c.atr_period))


def swings(r): return [(s.kind, s.index, s.price, s.confirmed_at) for s in r.swings]
def breaks(r): return [(b.kind, b.direction, b.index, b.level, b.swing_index) for b in r.breaks]
def gaps(r): return [(g.direction, g.formed_at, g.top, g.bottom, g.touched_at, g.filled_at) for g in r.gaps]
def blocks(r): return [(o.direction, o.formed_at, o.source_index, o.top, o.bottom, o.open, o.close, o.trigger,
                        o.touched_at, o.broken_at) for o in r.order_blocks]
def sweeps(r): return [(s.side, s.index, s.level, s.swing_index, s.count, s.of_equal_level) for s in r.sweeps]
def equals(r): return [(e.side, e.level, e.first_index, e.second_index, e.formed_at, e.consumed_at) for e in r.equal_levels]


# ------------------------------------------------------------------ swings
def test_swings_by_hand_and_when_they_become_known():
    # strength 2. Highs 1 2 5 3 2 3 6 3 2 1, lows 0 1 4 2 1 2 5 2 1 0.
    # High at 2 (5): the two bars before (1, 2) are lower, the two after (3, 2) are not higher.
    # High at 6 (6): before (2, 3), after (3, 2). The 3 at index 5 is not above the 3 before it.
    # Low at 4 (1): before (4, 2) are higher, after (2, 5) are not lower.
    bars = hl([1, 2, 5, 3, 2, 3, 6, 3, 2, 1], [0, 1, 4, 2, 1, 2, 5, 2, 1, 0])
    assert swings(run(bars, swing_strength=2)) == [("high", 2, 5, 4), ("low", 4, 1, 6), ("high", 6, 6, 8)]


def test_equal_highs_side_by_side_count_once_and_the_first_one_wins():
    bars = hl([1, 2, 5, 5, 2, 1, 0], [0, 1, 4, 4, 1, 0, 0])
    assert [s for s in swings(run(bars, swing_strength=2)) if s[0] == "high"] == [("high", 2, 5, 4)]


def test_a_peak_in_the_last_bars_is_not_a_swing_yet():
    bars = hl([1, 2, 3, 4, 5], [0, 1, 2, 3, 4])
    assert swings(run(bars, swing_strength=2)) == []


def test_a_swing_is_invisible_until_it_is_confirmed():
    bars = hl([1, 2, 5, 3, 2, 3, 6, 3, 2, 1], [0, 1, 4, 2, 1, 2, 5, 2, 1, 0])
    a = analyze(bars, cfg(swing_strength=2))
    assert a.at(3)["structure"]["last_swing_high"] is None
    assert a.at(4)["structure"]["last_swing_high"] == {"index": 2, "time": T0 + 2 * STEP, "price": 5, "confirmed_at": 4}
    assert a.at(7)["structure"]["last_swing_high"]["index"] == 2
    assert a.at(8)["structure"]["last_swing_high"]["index"] == 6


# ------------------------------------------------------------------ BOS, CHoCH, trend, order blocks, premium and discount
ZIGZAG = ohlc([(10, 11, 9, 10), (10.5, 14, 10, 13), (13, 13, 11, 12), (12, 12.5, 10.5, 11), (11.5, 14, 11.5, 13.5),
               (13.5, 15, 13, 14.5), (14.5, 14.8, 13.2, 13.5), (13.4, 13.6, 12, 12.2), (12.6, 13, 12.5, 12.8),
               (12.8, 12.8, 11.5, 11.8), (11.9, 12.5, 11.8, 12.4), (12.4, 13.5, 12.2, 13.4), (13.0, 13.0, 12.0, 12.1),
               (12.6, 14.6, 12.5, 14.2), (13.8, 14.0, 13.0, 13.5)])


def test_swings_in_the_zigzag():
    # strength 1: highs at 1 (14), 5 (15), 11 (13.5), 13 (14.6); lows at 3 (10.5), 7 (12), 9 (11.5), 12 (12)
    assert swings(run(ZIGZAG)) == [("high", 1, 14, 2), ("low", 3, 10.5, 4), ("high", 5, 15, 6), ("low", 7, 12, 8),
                                   ("low", 9, 11.5, 10), ("high", 11, 13.5, 12), ("low", 12, 12.0, 13),
                                   ("high", 13, 14.6, 14)]


def test_structure_breaks_by_hand():
    r = run(ZIGZAG)
    # bar 5 closes at 14.5, above the swing high 14 (bar 1): the first break, so it has nothing to change from: BOS up.
    # bar 9 closes at 11.8, below the swing low 12 (bar 7) while the trend is up: CHoCH down.
    # bar 13 closes at 14.2, above the swing high 13.5 (bar 11) while the trend is down: CHoCH up.
    assert breaks(r) == [("BOS", "up", 5, 14, 1), ("CHoCH", "down", 9, 12, 7), ("CHoCH", "up", 13, 13.5, 11)]
    assert r.trend == [None] * 5 + ["bullish"] * 4 + ["bearish"] * 4 + ["bullish"] * 2


def test_a_swing_is_broken_once_and_a_break_needs_a_close_not_a_wick():
    # bar 6 trades above the broken swing 14 and bar 4's wick reaches 14, but only a close counts, and only once
    assert [b for b in breaks(run(ZIGZAG)) if b[4] == 1] == [("BOS", "up", 5, 14, 1)]


def test_the_swing_pattern_by_hand():
    r = run(ZIGZAG)
    # needs two confirmed highs and two confirmed lows. Bar 8: highs 14, 15 (HH), lows 10.5, 12 (HL).
    # Bar 10: the lows are now 12, 11.5 (LL). Bar 12: highs 15, 13.5 (LH). Bar 13: lows 11.5, 12 (HL). Bar 14: highs 13.5, 14.6 (HH)
    assert r.pattern == [None] * 8 + ["HH+HL", "HH+HL", "HH+LL", "HH+LL", "LH+LL", "LH+HL", "HH+HL"]
    a = analyze(ZIGZAG, cfg())
    assert [a.at(t)["structure"]["state"] for t in (7, 8, 10, 12, 13, 14)] == \
        [None, "bullish", "consolidation", "bearish", "consolidation", "bullish"]


def test_order_blocks_by_hand():
    r = run(ZIGZAG)
    # Up break at 5 of the swing at 1: the lowest low in bars 2..5 is 10.5 at bar 3. Bar 3 closed (11) below
    # its open (12), so it is the block: 10.5 to 12.5. Price comes back into it at bar 7 (low 12 <= 12.5).
    # Down break at 9 of the swing at 7: the highest high in bars 8..9 is 13 at bar 8, an up candle (12.6 -> 12.8):
    # block 12.5 to 13. Touched at bar 10 (high 12.5), broken at bar 11 (closed 13.4 above 13).
    # Up break at 13 of the swing at 11: the lowest low in bars 12..13 is 12.0 at bar 12, a down candle: block 12 to 13.
    assert blocks(r) == [("bullish", 5, 3, 12.5, 10.5, 12, 11, "BOS", 7, None),
                         ("bearish", 9, 8, 13, 12.5, 12.6, 12.8, "CHoCH", 10, 11),
                         ("bullish", 13, 12, 13.0, 12.0, 13.0, 12.1, "CHoCH", 14, None)]


def test_no_candle_of_the_right_colour_means_no_order_block_and_nothing_invented():
    bars = ohlc([(9, 10, 8, 9), (9, 12, 9, 11), (11, 11.5, 10.5, 11.4), (11.4, 12.6, 11.3, 12.5)])
    r = run(bars)
    assert breaks(r) == [("BOS", "up", 3, 12, 1)]
    assert r.order_blocks == []              # the only candidate, bar 2, closed above its open


def test_order_block_state_as_of_each_bar():
    a = analyze(ZIGZAG, cfg())
    def listed(t): return [(o["direction"], o["source_index"], o["touched"]) for o in a.at(t)["structure"]["open_order_blocks"]]
    assert listed(4) == []                                                       # not known before the break
    assert listed(6) == [("bullish", 3, False)]
    assert listed(7) == [("bullish", 3, True)]
    assert listed(10) == [("bullish", 3, True), ("bearish", 8, True)]
    assert listed(11) == [("bullish", 3, True)]                                  # the bearish block was broken at 11


def test_premium_and_discount_by_hand():
    a = analyze(ZIGZAG, cfg())
    # bar 8: latest swing high 15 (bar 5), latest swing low 12 (bar 7): equilibrium 13.5. The close, 12.8, is in discount.
    d = a.at(8)["structure"]["dealing_range"]
    assert (d["high"], d["low"], d["equilibrium"], d["zone"]) == (15, 12, 13.5, "discount")
    assert d["position"] == approx((12.8 - 12) / 3)
    # bar 14: high 14.6 (bar 13), low 12.0 (bar 12): equilibrium 13.3. The close, 13.5, is in premium.
    d = a.at(14)["structure"]["dealing_range"]
    assert (d["high"], d["low"], d["zone"]) == (14.6, 12.0, "premium")
    assert d["position"] == approx(1.5 / 2.6)
    assert a.at(3)["structure"]["dealing_range"] is None        # no swing low confirmed yet


def test_a_close_exactly_halfway_is_equilibrium():
    bars = ohlc([(10, 11, 9, 10), (10, 14, 10, 12), (12, 13, 11, 12), (12, 12.5, 10, 11), (11, 12, 10.5, 12)])
    d = analyze(bars, cfg()).at(4)["structure"]["dealing_range"]
    assert d == {"high": 14, "low": 10, "equilibrium": 12.0, "position": 0.5, "zone": "equilibrium"}


def rally(dip_low):
    """A swing high of 12 (bar 1), then a rally in which every bar's high is above the one before, so that no later swing
    high is confirmed, with one outside bar (bar 6) whose low, dip_low, makes a swing low."""
    return ohlc([(9, 10, 8, 9), (9, 12, 9, 11), (11, 11.5, 10, 10.5), (10.5, 13, 10.5, 12.8), (12.8, 14, 12.6, 13.8),
                 (13.8, 15, 13.0, 14.8), (14.8, 16, dip_low, 15.8), (15.8, 17, 13.1, 16.8)])


@pytest.mark.parametrize("dip, has_range", [(12.9, False), (12.0, False), (11.9, True)])
def test_a_dealing_range_needs_the_latest_swing_low_to_be_below_the_latest_swing_high(dip, has_range):
    # the only swing high is 12. A swing low above it (12.9) or level with it (12.0) leaves no range to be in; one below (11.9) does.
    bars = rally(dip)
    r = run(bars)
    assert [s for s in swings(r) if s[0] == "high"] == [("high", 1, 12, 2)]
    assert [s for s in swings(r) if s[0] == "low"] == [("low", 6, dip, 7)]
    d = analyze(bars, cfg()).at(7)["structure"]["dealing_range"]
    if has_range:
        assert (d["high"], d["low"], d["zone"]) == (12, 11.9, "premium")
    else:
        assert d is None
    assert r.dealing_high[7] == (12 if has_range else None)


def test_what_the_snapshot_lists_is_limited_to_recent_events_and_to_the_list_length():
    a = analyze(ZIGZAG, cfg(recent_bars=3))
    s = a.at(14)["structure"]
    assert [b["index"] for b in s["recent_breaks"]] == [13]      # only breaks after bar 11
    assert s["last_break"]["index"] == 13 and s["last_break"]["bars_ago"] == 1
    assert [b["index"] for b in analyze(ZIGZAG, cfg(listed=2)).at(14)["structure"]["recent_breaks"]] == [9, 13]
    assert analyze(ZIGZAG, cfg()).at(8)["structure"]["last_break"]["bars_ago"] == 3


# ------------------------------------------------------------------ fair value gaps
GAPS = ohlc([(10, 11, 9, 10), (10, 13, 10, 12.5), (12.5, 14, 12, 13.5), (13.5, 14, 11.5, 12), (12, 12.5, 10.5, 11),
             (11, 11.5, 10, 10.2), (10.2, 10.6, 8, 8.5), (8.5, 9, 8.2, 8.8), (8.8, 9.6, 8.4, 9.4), (9.4, 10.2, 8.9, 10.1)])


def test_fair_value_gaps_by_hand():
    # bar 2 opens above bar 0's high (low 12 > 11): bullish gap 11..12. Bar 3 dips to 11.5 (touched), bar 4 to 10.5 (filled).
    # bar 7's high 9 is below bar 5's low 10: bearish gap 9..10. Bar 8 reaches 9.6 (touched), bar 9 reaches 10.2 (filled).
    # bar 5 against bar 3: the high 11.5 is not below the low 11.5, so there is no gap.
    assert gaps(run(GAPS)) == [("bullish", 2, 12, 11, 3, 4), ("bearish", 7, 10, 9, 8, 9)]


def test_gap_state_as_of_each_bar():
    a = analyze(GAPS, cfg())
    def listed(t): return [(g["direction"], g["top"], g["bottom"], g["size"], g["touched"]) for g in a.at(t)["structure"]["open_fair_value_gaps"]]
    assert listed(1) == []
    assert listed(2) == [("bullish", 12, 11, 1, False)]
    assert listed(3) == [("bullish", 12, 11, 1, True)]
    assert listed(4) == []                                       # filled at bar 4
    assert listed(7) == [("bearish", 10, 9, 1, False)]
    assert listed(8) == [("bearish", 10, 9, 1, True)]
    assert listed(9) == []


def test_small_gaps_are_ignored_relative_to_atr_and_a_missing_atr_never_lets_one_through():
    # atr_period 1 makes ATR the bar's own true range. At bar 2 it is 2, so 0.6 ATR = 1.2 and the gap of 1.0 is too small.
    # At bar 7 it is 0.8, so 0.6 ATR = 0.48 and the gap of 1.0 stays.
    assert gaps(run(GAPS, fvg_min_atr=0.6)) == [("bearish", 7, 10, 9, 8, 9)]
    assert gaps(run(GAPS, fvg_min_atr=0.1, atr_period=14)) == []         # ATR needs 14 bars; with fewer there is no filter to apply


def test_a_gap_exactly_as_big_as_the_limit_is_kept():
    # bar 2 opens at a low of 11.5, above bar 0's high of 11: a gap 0.5 wide. With an ATR of 1.0 and a limit of 0.5 ATR
    # that is exactly the limit (0.5 is exact in binary, so there is no rounding to argue about).
    bars = ohlc([(10, 11, 9, 10), (10, 12, 10, 11.8), (11.8, 12.5, 11.5, 12)])
    atr = [1.0, 1.0, 1.0]
    assert gaps(st.analyze_structure(bars, cfg(fvg_min_atr=0.5), atr)) == [("bullish", 2, 11.5, 11, None, None)]
    assert gaps(st.analyze_structure(bars, cfg(fvg_min_atr=0.51), atr)) == []


def test_the_snapshot_keeps_the_newest_gaps_when_it_has_to_cut_the_list():
    # two bullish gaps are open at bar 4: 11..12 (formed at bar 2) and 14..15 (formed at bar 4). Bar 3 reaches no gap.
    bars = ohlc([(10, 11, 9, 10), (10, 13, 10, 12.5), (12.5, 14, 12, 13.5), (13.5, 16, 12.9, 15.5), (15.5, 17, 15, 16.5)])
    assert [g["formed_at"] for g in analyze(bars, cfg()).at(4)["structure"]["open_fair_value_gaps"]] == [2, 4]
    assert [g["formed_at"] for g in analyze(bars, cfg(listed=1)).at(4)["structure"]["open_fair_value_gaps"]] == [4]


# ------------------------------------------------------------------ liquidity sweeps
SWEEP = ohlc(SWEEP_ROWS)


def test_a_wick_through_a_swing_high_that_closes_back_below_is_a_sweep():
    r = run(SWEEP)
    # swing high 12 (bar 1). Bar 3 reaches 12.6 and closes 11.8, back below it: a sweep, 0.6 beyond the level.
    # Bar 5 reaches 12.7 above the later swing high 12.6 but closes at 12.65 above it: that is a break, not a sweep.
    assert sweeps(r) == [("high", 3, 12.0, 1, 1, False)]
    assert r.sweeps[0].extent == approx(0.6)
    assert breaks(r) == [("BOS", "up", 5, 12.6, 3)]


def test_the_mirror_image_is_a_sweep_of_lows():
    r = run(mirror(SWEEP))
    assert sweeps(r) == [("low", 3, 8.0, 1, 1, False)]
    assert r.sweeps[0].extent == approx(0.6)
    assert breaks(r) == [("BOS", "down", 5, 7.4, 3)]


def test_a_wick_that_only_touches_the_level_is_not_a_sweep():
    # SWEEP, but bar 3 only reaches 12.0, the swing high's own price: beyond has to mean strictly beyond
    rows = list(SWEEP_ROWS)
    rows[3] = (10.5, 12.0, 10.2, 11.8)
    assert sweeps(run(ohlc(rows))) == []
    assert sweeps(run(mirror(ohlc(rows)))) == []


def test_a_sweep_stops_being_recent_after_recent_bars():
    # the sweep is on bar 3. At bar 5 it is two bars old: a window of 3 bars still lists it and a window of 2 does not.
    assert [s["index"] for s in analyze(SWEEP, cfg(recent_bars=3)).at(5)["structure"]["recent_sweeps"]] == [3]
    assert analyze(SWEEP, cfg(recent_bars=2)).at(5)["structure"]["recent_sweeps"] == []
    assert [s["index"] for s in analyze(SWEEP, cfg(recent_bars=2)).at(4)["structure"]["recent_sweeps"]] == [3]


def test_one_bar_that_sweeps_two_levels_is_one_sweep_at_the_highest():
    bars = ohlc([(9, 10, 8, 9), (9, 12, 9, 11), (11, 11.5, 10, 10.5), (10.5, 11.8, 10.2, 11), (11, 11.0, 10.4, 10.6),
                 (10.6, 12.5, 10.4, 11.0)])
    r = run(bars)
    assert sweeps(r) == [("high", 5, 12.0, 1, 2, False)]
    assert r.sweeps[0].extent == approx(0.5)


# ------------------------------------------------------------------ equal highs and lows
EQUAL = ohlc([(9, 10, 8, 9), (9, 12, 9, 11), (11, 11.5, 10, 10.5), (10.5, 11, 9.5, 10), (10, 11.2, 9.8, 11),
              (11.2, 12.05, 10.9, 11.4), (11.4, 11.6, 10.6, 11), (11, 12.3, 10.8, 11.5)])


def test_equal_highs_by_hand():
    r = run(EQUAL)
    # swing highs 12 (bar 1) and 12.05 (bar 5). At bar 6 the true range, and so the ATR (period 1), is 1.0, so the
    # tolerance is 0.1 and they differ by 0.05. No bar between them (highs 11.5, 11, 11.2) went above 12.05.
    # The level is the higher of the two. Bar 7 trades above it (12.3), which consumes the level.
    assert equals(r) == [("high", 12.05, 1, 5, 6, 7)]
    # bar 5 (12.05) went above 12 and closed back below: a sweep of the first high, made before the pair existed.
    # bar 7 (12.3) goes above 12.05 and closes back below: a sweep of the second high, which is part of an equal level.
    assert sweeps(r) == [("high", 5, 12, 1, 1, False), ("high", 7, 12.05, 5, 1, True)]


def test_levels_further_apart_than_the_tolerance_are_not_equal():
    assert equals(run(EQUAL, eq_tolerance_atr=0.04)) == []       # 0.04 * 1.0 < 0.05


def test_an_earlier_swing_too_far_back_does_not_pair():
    assert equals(run(EQUAL, eq_lookback_bars=3)) == []          # bars 1 and 5 are four apart
    assert len(equals(run(EQUAL, eq_lookback_bars=4))) == 1


def test_a_bar_between_that_traded_higher_breaks_the_pair():
    rows = list(zip(*[(b.open, b.high, b.low, b.close) for b in EQUAL]))
    spike = [(o, h, l, c) for o, h, l, c in zip(*rows)]
    spike[3] = (10.5, 12.5, 9.5, 10)                             # a higher high between the two
    assert equals(run(ohlc(spike))) == []


def test_a_difference_exactly_at_the_tolerance_is_still_equal():
    # swing highs 12 and 12.5 differ by 0.5. With an ATR of 1.0 and a tolerance of 0.5 ATR that is exactly the tolerance.
    rows = [(b.open, b.high, b.low, b.close) for b in EQUAL]
    rows[5] = (11.2, 12.5, 10.9, 11.4)
    bars, atr = ohlc(rows), [1.0] * 8
    assert [(e[0], e[1], e[2], e[3]) for e in equals(st.analyze_structure(bars, cfg(eq_tolerance_atr=0.5), atr))] == \
        [("high", 12.5, 1, 5)]
    assert equals(st.analyze_structure(bars, cfg(eq_tolerance_atr=0.49), atr)) == []


def test_a_new_swing_pairs_with_the_newest_earlier_one_in_range():
    # swing highs 12.0 (bar 1), 12.04 (bar 5) and 12.08 (bar 9), every pair within the tolerance of 0.1.
    # The newest pairs with its predecessor: (1, 5) and then (5, 9). It does not reach back over 12.04 to bar 1.
    bars = ohlc([(9, 10, 8, 9), (9, 12.0, 9, 11), (11, 11.5, 10, 10.5), (10.5, 11, 9.5, 10), (10, 11.2, 9.8, 11),
                 (11, 12.04, 10.9, 11.4), (11.4, 11.6, 10.6, 11), (11, 11.4, 10.4, 11.2), (11.2, 11.5, 10.5, 11),
                 (11, 12.08, 10.9, 11.5), (11.5, 11.7, 10.7, 11.1)])
    assert [e[:5] for e in equals(run(bars))] == [("high", 12.04, 1, 5, 6), ("high", 12.08, 5, 9, 10)]


def test_an_equal_level_is_consumed_by_trading_beyond_it_not_by_touching_it():
    rows = [(b.open, b.high, b.low, b.close) for b in EQUAL]
    rows[7] = (11, 12.05, 10.8, 11.5)                           # reaches the level 12.05 exactly
    assert equals(run(ohlc(rows))) == [("high", 12.05, 1, 5, 6, None)]
    assert [e["level"] for e in analyze(ohlc(rows), cfg()).at(7)["structure"]["equal_levels"]] == [12.05]
    low_rows = [(b.open, b.high, b.low, b.close) for b in mirror(ohlc(rows))]
    assert equals(run(ohlc(low_rows)))[0][5] is None


def test_equal_lows_are_the_mirror_image():
    r = run(mirror(EQUAL))
    assert equals(r) == [("low", 20 - 12.05, 1, 5, 6, 7)]


def test_equal_levels_known_so_far_are_listed_until_consumed():
    a = analyze(EQUAL, cfg())
    assert a.at(5)["structure"]["equal_levels"] == []
    assert [(e["level"], e["formed_at"]) for e in a.at(6)["structure"]["equal_levels"]] == [(12.05, 6)]
    assert a.at(7)["structure"]["equal_levels"] == []
    assert [s["of_equal_level"] for s in a.at(7)["structure"]["recent_sweeps"]] == [False, True]


# ------------------------------------------------------------------ up and down are treated alike
FLIP = {"up": "down", "down": "up", "bullish": "bearish", "bearish": "bullish", "high": "low", "low": "high"}
PATTERN_FLIP_HIGH = {"HL": "LH", "LL": "HH", "EL": "EH"}      # the mirrored highs are the original lows turned over
PATTERN_FLIP_LOW = {"HH": "LL", "LH": "HL", "EH": "EL"}
K = 2000.0


def check_mirror(bars):
    config = AnalysisConfig(swing_strength=2, fvg_min_atr=0.0, eq_tolerance_atr=0.3)
    up = analyze(bars, config, 300)
    down = analyze(mirror(bars, K), config, 300)
    a, b = up.structure, down.structure
    assert sorted((FLIP[s.kind], s.index, s.confirmed_at) for s in a.swings) == sorted((s.kind, s.index, s.confirmed_at) for s in b.swings)
    assert [(x.kind, FLIP[x.direction], x.index, x.swing_index) for x in a.breaks] == [(x.kind, x.direction, x.index, x.swing_index) for x in b.breaks]
    assert [K - x.level for x in a.breaks] == approx([x.level for x in b.breaks])
    assert [(FLIP[x.direction], x.formed_at, x.touched_at, x.filled_at) for x in a.gaps] == [(x.direction, x.formed_at, x.touched_at, x.filled_at) for x in b.gaps]
    assert [K - x.bottom for x in a.gaps] == approx([x.top for x in b.gaps])
    assert [(FLIP[x.direction], x.formed_at, x.source_index, x.trigger, x.touched_at, x.broken_at) for x in a.order_blocks] == \
        [(x.direction, x.formed_at, x.source_index, x.trigger, x.touched_at, x.broken_at) for x in b.order_blocks]
    # a bar can sweep both sides; each list is written high side first, so put both in (bar, side) order before comparing
    sa = sorted(a.sweeps, key=lambda x: (x.index, FLIP[x.side]))
    sb = sorted(b.sweeps, key=lambda x: (x.index, x.side))
    assert [(FLIP[x.side], x.index, x.swing_index, x.count, x.of_equal_level) for x in sa] == [(x.side, x.index, x.swing_index, x.count, x.of_equal_level) for x in sb]
    assert [K - x.level for x in sa] == approx([x.level for x in sb])
    assert [x.extent for x in sa] == approx([x.extent for x in sb])
    assert sorted((FLIP[x.side], x.first_index, x.second_index, x.formed_at, x.consumed_at) for x in a.equal_levels) == \
        sorted((x.side, x.first_index, x.second_index, x.formed_at, x.consumed_at) for x in b.equal_levels)
    assert [K - x.level for x in sorted(a.equal_levels, key=lambda e: (e.formed_at, FLIP[e.side], e.first_index))] == \
        approx([x.level for x in sorted(b.equal_levels, key=lambda e: (e.formed_at, e.side, e.first_index))])
    assert [None if t is None else FLIP[t] for t in a.trend] == b.trend
    assert [None if p is None else PATTERN_FLIP_HIGH[p[-2:]] + "+" + PATTERN_FLIP_LOW[p[:2]] for p in a.pattern] == b.pattern
    assert [None if h is None else K - h for h in a.dealing_high] == approx([None if l is None else l for l in b.dealing_low])
    # the random walks must actually produce every kind of event and every way one can end, or this proves nothing
    assert {x.kind for x in a.breaks} == {"BOS", "CHoCH"} and {x.direction for x in a.breaks} == {"up", "down"}
    assert a.gaps and a.order_blocks and a.sweeps and a.equal_levels
    assert any(g.filled_at is not None for g in a.gaps) and any(o.touched_at is not None for o in a.order_blocks)
    assert any(o.broken_at is not None for o in a.order_blocks) and any(e.consumed_at is not None for e in a.equal_levels)
    assert any(s.of_equal_level for s in a.sweeps) and {s.side for s in a.sweeps} == {"high", "low"}


@pytest.mark.parametrize("seed", range(8))
def test_every_rule_treats_up_and_down_alike(seed):
    check_mirror(walk(400, seed=seed, start=1000.0, step=300))


@pytest.mark.parametrize("seed", range(8))
def test_up_and_down_stay_alike_when_prices_tie_all_the_time(seed):
    # ties are where a strict "<" against a loose "<=" hides an up/down difference; real gold quotes tie constantly
    bars = coarse(walk(400, seed=seed, start=1000.0, step=300, spread=1.5, wick=1.0))
    ties = sum(1 for x, y in zip(bars, bars[1:]) if x.high == y.high or x.low == y.low)
    assert ties > 20, "the grid is too fine to produce ties"
    check_mirror(bars)


def events_of(analysis):
    """Everything the rules decided, with prices left out, so two runs can be compared for the decisions alone."""
    s, r = analysis.structure, analysis.regime
    return {
        "swings": [(x.kind, x.index, x.confirmed_at) for x in s.swings],
        "breaks": [(x.kind, x.direction, x.index, x.swing_index) for x in s.breaks],
        "gaps": [(x.direction, x.formed_at, x.touched_at, x.filled_at) for x in s.gaps],
        "blocks": [(x.direction, x.formed_at, x.source_index, x.trigger, x.touched_at, x.broken_at) for x in s.order_blocks],
        "sweeps": [(x.side, x.index, x.swing_index, x.count, x.of_equal_level) for x in s.sweeps],
        "equal": [(x.side, x.first_index, x.second_index, x.formed_at, x.consumed_at) for x in s.equal_levels],
        "trend": s.trend, "pattern": s.pattern,
        "volatility": r.volatility,
        "breakouts": [(x.direction, x.index) for x in r.breakouts],
        "failed": [(x.direction, x.breakout_index, x.index) for x in r.failed],
    }


@pytest.mark.parametrize("scale, shift", [(1.0, 1024.0), (2.0, 0.0), (0.5, 0.0), (4.0, 8192.0), (1.0, -300.0)])
@pytest.mark.parametrize("seed", range(3))
def test_the_rules_do_not_depend_on_the_price_level_or_unit(seed, scale, shift):
    # shifting and scaling by exactly representable amounts changes no comparison, so every decision must be identical.
    # A hidden constant in price units (a fixed tolerance, an epsilon) would break this.
    cfg = AnalysisConfig(swing_strength=2, fvg_min_atr=0.1, eq_tolerance_atr=0.3, breakout_window=10, vol_mean_window=30)
    base = coarse(vol_walk(CALM_WILD, seed=seed))
    a, b = analyze(base, cfg, 300), analyze(transform(base, scale, shift), cfg, 300)
    ea, eb = events_of(a), events_of(b)
    assert ea == eb
    assert all(ea[k] for k in ("swings", "breaks", "gaps", "blocks", "sweeps", "equal", "breakouts", "failed"))
    assert {"expansion", "contraction"} <= set(ea["volatility"])
    # and the prices the events carry move with the transformation
    assert [x.level for x in b.structure.breaks] == [x.level * scale + shift for x in a.structure.breaks]
    assert [(x.top, x.bottom) for x in b.structure.gaps] == [(x.top * scale + shift, x.bottom * scale + shift) for x in a.structure.gaps]
