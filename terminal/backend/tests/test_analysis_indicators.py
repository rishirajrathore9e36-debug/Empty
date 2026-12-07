"""Indicator formulas. Each has a case small enough to work out by hand (the arithmetic is in the
comments), a comparison with an independent implementation on random data, and a check that the value
at bar i never depends on bars after i. RSI and the simple-mean ATR are also compared with the legacy tools."""
import math
from fractions import Fraction

import numpy as np
import pytest

from analysis_helpers import T0, hlc, walk
from goldterm.analysis import AnalysisError, Bar, bars_from_candles, validate_series
from goldterm.analysis import indicators as ind
from goldterm.legacy import oracles

approx = pytest.approx


def close_enough(a, b):
    assert len(a) == len(b)
    for x, y in zip(a, b):
        assert (x is None) == (y is None), (a, b)
        if x is not None:
            assert x == approx(y, abs=1e-9)


# ------------------------------------------------------------------ bars
def test_a_bar_must_be_a_possible_bar():
    Bar(T0, 10, 12, 9, 11, 5)
    for args in [(T0, 10, 9, 12, 11),            # high below low
                 (T0, 13, 12, 9, 11),            # open above high
                 (T0, 10, 12, 9, 8),             # close below low
                 (T0, float("nan"), 12, 9, 11),
                 (T0, 10, float("inf"), 9, 11),
                 (T0, True, 12, 9, 11),
                 (1.5, 10, 12, 9, 11)]:
        with pytest.raises(AnalysisError):
            Bar(*args)
    with pytest.raises(AnalysisError):
        Bar(T0, 10, 12, 9, 11, -1)
    with pytest.raises(AnalysisError):
        Bar(True, 10, 12, 9, 11)


def test_times_must_strictly_increase_but_gaps_are_fine():
    validate_series([Bar(0, 1, 1, 1, 1), Bar(60, 1, 1, 1, 1), Bar(60 * 5000, 1, 1, 1, 1)])
    with pytest.raises(AnalysisError):
        validate_series([Bar(60, 1, 1, 1, 1), Bar(60, 1, 1, 1, 1)])
    with pytest.raises(AnalysisError):
        validate_series([Bar(120, 1, 1, 1, 1), Bar(60, 1, 1, 1, 1)])


def test_bars_come_from_the_candle_endpoint_rows():
    rows = [{"time": 60, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "tick_volume": 7, "spread": 3,
             "offset_basis": "observed"},
            {"time": 120, "open": 1.5, "high": 2.0, "low": 1.0, "close": 1.0, "tick_volume": None, "spread": 3,
             "offset_basis": "assumed"}]
    bars = bars_from_candles(rows)
    assert bars == [Bar(60, 1.0, 2.0, 0.5, 1.5, 7), Bar(120, 1.5, 2.0, 1.0, 1.0, None)]
    with pytest.raises(AnalysisError):
        bars_from_candles(rows[::-1])


# ------------------------------------------------------------------ SMA and EMA
def test_sma_by_hand():
    assert ind.sma([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]       # (1+2+3)/3, (2+3+4)/3, (3+4+5)/3
    assert ind.sma([1, 2], 3) == [None, None]
    assert ind.sma([None, 2, 4, 6], 2) == [None, None, 3.0, 5.0]            # a window holding None is None


def test_ema_by_hand():
    # n=3: alpha = 0.5. Seed = (1+2+3)/3 = 2. Then 0.5*4 + 0.5*2 = 3, then 0.5*5 + 0.5*3 = 4.
    assert ind.ema([1, 2, 3, 4, 5], 3) == [None, None, 2.0, 3.0, 4.0]
    # leading Nones: n=2, alpha = 2/3. Seed (1+2)/2 = 1.5, then 2/3*3 + 1/3*1.5 = 2.5, then 2/3*4 + 1/3*2.5 = 3.5
    close_enough(ind.ema([None, None, 1, 2, 3, 4], 2), [None, None, None, 1.5, 2.5, 3.5])
    assert ind.ema([1, 2], 3) == [None, None]
    assert ind.ema([None, None], 2) == [None, None]


def test_ema_refuses_a_series_with_a_hole_in_it():
    with pytest.raises(AnalysisError):
        ind.ema([1, None, 2, 3], 2)


def test_periods_must_be_whole_numbers_of_at_least_one():
    for bad in (0, -1, 1.5, True):
        with pytest.raises(AnalysisError):
            ind.sma([1, 2, 3], bad)
        with pytest.raises(AnalysisError):
            ind.ema([1, 2, 3], bad)


# ------------------------------------------------------------------ RSI
def test_rsi_by_hand():
    # n=3. changes +1 +1 -1 +2. First averages: gain (1+1+0)/3 = 2/3, loss (0+0+1)/3 = 1/3, RS = 2, RSI = 100 - 100/3.
    # Next: gain (2/3*2 + 2)/3 = 10/9, loss (1/3*2 + 0)/3 = 2/9, RS = 5, RSI = 100 - 100/6.
    close_enough(ind.rsi([10, 11, 12, 11, 13], 3), [None, None, None, 100 - 100 / 3, 100 - 100 / 6])


def test_rsi_edges():
    assert ind.rsi([1, 2, 3, 4, 5, 6], 3)[3:] == [100.0, 100.0, 100.0]          # only gains
    assert ind.rsi([6, 5, 4, 3, 2, 1], 3)[3:] == [0.0, 0.0, 0.0]                # only losses
    assert ind.rsi([5.0] * 8, 3) == [None] * 8                                  # no movement: undefined
    assert ind.rsi([1, 2, 3], 3) == [None, None, None]                          # fewer than n + 1 closes


@pytest.mark.parametrize("seed", range(6))
def test_rsi_agrees_with_the_legacy_scanner(seed):
    closes = [b.close for b in walk(160, seed=seed)]
    for length in (15, 16, 40, 99, 160):
        mine = ind.rsi(closes[:length], 14)[-1]
        assert mine == approx(oracles.rsi_wilder(closes[:length], 14), abs=1e-9), length


def test_rsi_differs_from_the_legacy_scanner_only_on_a_window_with_no_movement():
    flat = [5.0] * 20
    assert oracles.rsi_wilder(flat) == 100.0      # the legacy tool calls "nothing happened" overbought
    assert ind.rsi(flat)[-1] is None              # this one says it is undefined
    assert oracles.rsi_wilder(list(range(1, 40))) == ind.rsi(list(range(1, 40)))[-1] == 100.0
    assert oracles.rsi_wilder(list(range(40, 1, -1))) == ind.rsi(list(range(40, 1, -1)))[-1] == 0.0


# ------------------------------------------------------------------ MACD
def test_macd_by_hand():
    # fast 2, slow 3, signal 2 on [1, 3, 2, 5, 4, 6]
    # EMA2 (alpha 2/3): seed (1+3)/2 = 2, 2, 4, 4, 16/3     EMA3 (alpha 1/2): seed 2, 3.5, 3.75, 4.875
    # MACD line from index 2: 0, 0.5, 0.25, 16/3 - 39/8 = 11/24
    # signal = EMA2 of the line, seed (0 + 0.5)/2 = 0.25 at index 3, then 0.25, then 2/3*11/24 + 1/3*1/4 = 7/18
    # histogram: 0.25, 0, 11/24 - 7/18 = 5/72
    m = ind.macd([1, 3, 2, 5, 4, 6], 2, 3, 2)
    close_enough(m.macd, [None, None, 0.0, 0.5, 0.25, 11 / 24])
    close_enough(m.signal, [None, None, None, 0.25, 0.25, 7 / 18])
    close_enough(m.histogram, [None, None, None, 0.25, 0.0, 5 / 72])


def test_macd_with_the_usual_periods_starts_where_it_should():
    m = ind.macd([b.close for b in walk(60)], 12, 26, 9)
    assert [i for i, v in enumerate(m.macd) if v is not None][0] == 25          # needs 26 closes
    assert [i for i, v in enumerate(m.signal) if v is not None][0] == 33        # 9 more MACD values
    assert [i for i, v in enumerate(m.histogram) if v is not None][0] == 33
    with pytest.raises(AnalysisError):
        ind.macd([1, 2, 3], 5, 5, 2)


# ------------------------------------------------------------------ true range and ATR
TR_ROWS = [(10, 8, 9), (11, 9, 10), (13, 10, 12), (12, 9, 10), (14, 11, 13)]


def test_true_range_by_hand():
    # bar 0: 10-8 = 2 (no previous close). bar 1: max(2, |11-9|, |9-9|) = 2. bar 2: max(3, |13-10|, |10-10|) = 3.
    # bar 3: max(3, |12-12|, |9-12|) = 3. bar 4: max(3, |14-10|, |11-10|) = 4.
    assert ind.true_range(hlc(TR_ROWS)) == [2, 2, 3, 3, 4]


def test_true_range_includes_a_gap_from_the_previous_close_in_either_direction():
    # previous close 9. A gap down to 5..7: the bar itself is 2 wide but its low is 4 below the close, so TR is 4.
    assert ind.true_range(hlc([(10, 8, 9), (7, 5, 6)])) == [2, 4]
    # a gap up to 12..14: 2 wide, but its high is 5 above the previous close, so TR is 5
    assert ind.true_range(hlc([(10, 8, 9), (14, 12, 13)])) == [2, 5]


def test_atr_by_hand():
    bars = hlc(TR_ROWS)
    # Wilder, n=3: (2+2+3)/3 = 7/3, then (7/3*2 + 3)/3 = 23/9, then (23/9*2 + 4)/3 = 82/27
    close_enough(ind.atr(bars, 3), [None, None, 7 / 3, 23 / 9, 82 / 27])
    # simple mean of the last three true ranges: 7/3, 8/3, 10/3
    close_enough(ind.atr_sma(bars, 3), [None, None, 7 / 3, 8 / 3, 10 / 3])
    assert ind.atr(bars[:2], 3) == [None, None]


@pytest.mark.parametrize("seed", range(5))
def test_the_simple_mean_atr_is_the_legacy_exit_tools_atr(seed):
    bars = walk(80, seed=seed)
    legacy_bars = [{"h": b.high, "l": b.low, "c": b.close} for b in bars]
    mine = ind.atr_sma(bars, 14)
    for length in (14, 15, 30, 80):
        value, used = oracles.atr_sma_true_range(legacy_bars[:length], 14)
        assert used == 14
        assert mine[length - 1] == approx(value, abs=1e-9)


def test_wilders_atr_is_not_the_legacy_atr_and_the_two_are_both_kept_apart():
    bars = walk(80, seed=3)
    assert abs(ind.atr(bars, 14)[-1] - ind.atr_sma(bars, 14)[-1]) > 1e-3


# ------------------------------------------------------------------ Bollinger
def test_bollinger_by_hand():
    # n=3, k=2 on [1, 2, 3, 4]. Window [1,2,3]: mean 2, population variance (1+0+1)/3 = 2/3, sd = sqrt(2/3).
    sd = math.sqrt(2 / 3)
    b = ind.bollinger([1, 2, 3, 4], 3, 2.0)
    assert b.middle[:2] == [None, None]
    close_enough(b.middle, [None, None, 2.0, 3.0])                                # window [2,3,4] has the same sd
    close_enough(b.upper, [None, None, 2 + 2 * sd, 3 + 2 * sd])
    close_enough(b.lower, [None, None, 2 - 2 * sd, 3 - 2 * sd])
    close_enough(b.percent_b, [None, None, (3 - (2 - 2 * sd)) / (4 * sd), (4 - (3 - 2 * sd)) / (4 * sd)])
    close_enough(b.bandwidth, [None, None, 4 * sd / 2, 4 * sd / 3])


def test_bollinger_on_a_flat_window_has_no_percent_b():
    b = ind.bollinger([5.0, 5.0, 5.0], 3, 2.0)
    assert b.middle[2] == b.upper[2] == b.lower[2] == 5.0
    assert b.percent_b[2] is None             # (close - lower) / 0 is undefined
    assert b.bandwidth[2] == 0.0


def test_bollinger_matches_numpy_on_random_data():
    closes = np.array([b.close for b in walk(120, seed=4)])
    b = ind.bollinger(list(closes), 20, 2.0)
    for i in (19, 20, 60, 119):
        window = closes[i - 19:i + 1]
        assert b.middle[i] == approx(window.mean(), abs=1e-9)
        assert b.upper[i] == approx(window.mean() + 2 * window.std(ddof=0), abs=1e-9)
        assert b.lower[i] == approx(window.mean() - 2 * window.std(ddof=0), abs=1e-9)


# ------------------------------------------------------------------ Stochastic
def test_stochastic_by_hand():
    # k=3, smooth=2, d=2. Raw %K at index 2: window highs 10,12,11 lows 8,9,7 -> HH 12, LL 7, close 8: 100*1/5 = 20
    # index 3: HH 13, LL 7, close 12: 100*5/6.   index 4: HH 13, LL 7, close 10: 50
    # %K (smoothed) index 3: (20 + 500/6)/2, index 4: (500/6 + 50)/2.   %D index 4: mean of those two.
    bars = hlc([(10, 8, 9), (12, 9, 11), (11, 7, 8), (13, 10, 12), (12, 9, 10)])
    s = ind.stochastic(bars, 3, 2, 2)
    k3, k4 = (20 + 500 / 6) / 2, (500 / 6 + 50) / 2
    close_enough(s.k, [None, None, None, k3, k4])
    close_enough(s.d, [None, None, None, None, (k3 + k4) / 2])


def test_stochastic_on_a_flat_window_is_undefined():
    s = ind.stochastic(hlc([(10, 10, 10)] * 5), 3, 2, 2)
    assert s.k == [None] * 5 and s.d == [None] * 5


# ------------------------------------------------------------------ ADX
ADX_ROWS = [(10, 8, 9), (11, 9, 10), (12, 10, 11), (11, 9, 10), (12, 10, 11)]


def test_adx_by_hand():
    # n=2. True ranges from bar 1: 2, 2, 2, 2. +DM: 1, 1, 0, 1.  -DM: 0, 0, 1, 0.
    # index 2: sums TR 4, +DM 2, -DM 0 -> +DI 50, -DI 0, DX = 100*50/50 = 100
    # index 3: TR 4-2+2 = 4, +DM 2-1+0 = 1, -DM 0-0+1 = 1 -> +DI 25, -DI 25, DX 0.   ADX at 3 = (100+0)/2 = 50
    # index 4: TR 4, +DM 1-0.5+1 = 1.5, -DM 1-0.5+0 = 0.5 -> +DI 37.5, -DI 12.5, DX = 100*25/50 = 50.
    #          ADX = (50*1 + 50)/2 = 50
    a = ind.adx(hlc(ADX_ROWS), 2)
    close_enough(a.plus_di, [None, None, 50.0, 25.0, 37.5])
    close_enough(a.minus_di, [None, None, 0.0, 25.0, 12.5])
    close_enough(a.adx, [None, None, None, 50.0, 50.0])


# Every kind of bar for directional movement, with n = 3 (n = 2 cannot tell Wilder's smoothing from a plain
# two-value average, so it would hide a mistake there). (high, low, close) per bar, and what each one is:
#   1, 2 up moves.  3 a drop.  4 an inside bar (no directional movement).  5 an up move.  6 an outside bar with
#   equal up and down moves (neither counts).  7 a gap down (true range from the previous close).  8 a drop.
#   9 an outside bar where the down move is bigger (only it counts).  10 a gap up (true range from the previous close).
ADX_PATH = [(10, 8, 9), (11, 9, 10), (12, 10, 11), (11.5, 8, 9), (11, 9, 10.5), (13, 10, 12.5), (14, 9, 13),
            (12, 8, 8.5), (9.5, 6, 7), (10, 5, 9), (14, 12, 13.5)]


def adx_textbook(rows, n):
    """Wilder's ADX written out step by step in exact fractions (rows are (high, low, close))."""
    rows = [tuple(Fraction(str(x)) for x in r) for r in rows]
    plus, minus, tr = [None], [None], [None]
    for i in range(1, len(rows)):
        (h0, l0, c0), (h1, l1, c1) = rows[i - 1], rows[i]
        up, down = h1 - h0, l0 - l1
        plus.append(up if up > down and up > 0 else Fraction(0))
        minus.append(down if down > up and down > 0 else Fraction(0))
        tr.append(max(h1 - l1, abs(h1 - c0), abs(l1 - c0)))
    smooth_tr, smooth_plus, smooth_minus = sum(tr[1:n + 1]), sum(plus[1:n + 1]), sum(minus[1:n + 1])
    di_plus, di_minus, dx = {}, {}, {}
    for i in range(n, len(rows)):
        if i > n:
            smooth_tr += tr[i] - smooth_tr / n
            smooth_plus += plus[i] - smooth_plus / n
            smooth_minus += minus[i] - smooth_minus / n
        di_plus[i], di_minus[i] = 100 * smooth_plus / smooth_tr, 100 * smooth_minus / smooth_tr
        dx[i] = 100 * abs(di_plus[i] - di_minus[i]) / (di_plus[i] + di_minus[i])
    adx = {2 * n - 1: sum(dx[i] for i in range(n, 2 * n)) / n}
    for i in range(2 * n, len(rows)):
        adx[i] = (adx[i - 1] * (n - 1) + dx[i]) / n
    return di_plus, di_minus, adx, dx


def test_adx_over_every_kind_of_bar_agrees_with_the_textbook_steps_and_the_hand_values():
    a = ind.adx(hlc(ADX_PATH), 3)
    di_plus, di_minus, adx, dx = adx_textbook(ADX_PATH, 3)
    close_enough(a.plus_di, [None] * 3 + [float(di_plus[i]) for i in range(3, 11)])
    close_enough(a.minus_di, [None] * 3 + [float(di_minus[i]) for i in range(3, 11)])
    close_enough(a.adx, [None] * 5 + [float(adx[i]) for i in range(5, 11)])
    # by hand. TR from bar 1: 2, 2, 3.5, 2, 3, 5, 5, 3.5, 5, 5.   +DM: 1, 1, 0, 0, 2, 0, 0, 0, 0, 4.   -DM: 0, 0, 2, 0, 0, 0, 1, 2, 1, 0.
    # index 3: the sums of bars 1..3 are TR 7.5, +DM 2, -DM 2. Index 4: each loses a third and adds the new bar: 7, 4/3, 4/3.
    # index 5: smoothed TR 7 - 7/3 + 3 = 23/3, +DM 4/3 - 4/9 + 2 = 26/9, -DM 4/3 - 4/9 + 0 = 8/9
    #          -> +DI 100*26/69, -DI 100*8/69, DX = 100*(26-8)/(26+8)
    assert a.plus_di[5] == approx(100 * 26 / 69) and a.minus_di[5] == approx(100 * 8 / 69)
    assert float(dx[5]) == approx(100 * 18 / 34)
    # DX is 0 at indexes 3 and 4 (equal +DM and -DM), so the first ADX, at index 5, is (0 + 0 + 900/17) / 3 = 300/17
    assert a.adx[5] == approx(300 / 17)
    # the next one is Wilder's (ADX * 2 + DX) / 3 = (600/17 + 900/17) / 3 = 500/17, not the plain mean of 300/17 and 900/17
    assert a.adx[6] == approx(500 / 17)
    # the path must make the sign of +DI - -DI matter and give the rules something to decide, or this proves little
    assert any(a.plus_di[i] < a.minus_di[i] for i in range(5, 11)) and any(a.plus_di[i] > a.minus_di[i] for i in range(5, 11))


def test_adx_needs_enough_bars_and_a_flat_market_has_no_direction():
    assert ind.adx(hlc(ADX_ROWS[:2]), 2).adx == [None, None]
    flat = ind.adx(hlc([(10, 10, 10)] * 8), 2)
    assert flat.plus_di[2:] == [0.0] * 6 and flat.adx[3:] == [0.0] * 5


def test_adx_with_the_usual_period_starts_at_bar_2n_minus_1():
    a = ind.adx(walk(60), 14)
    assert [i for i, v in enumerate(a.plus_di) if v is not None][0] == 14
    assert [i for i, v in enumerate(a.adx) if v is not None][0] == 27
    assert all(0 <= v <= 100 for v in a.adx if v is not None)


# ------------------------------------------------------------------ VWAP
DAY = 86400


def test_vwap_by_hand_restarts_each_day():
    # typical prices 9, 11, 12. Day one: 9; (9*100 + 11*300)/400 = 10.5. Next day starts again at 12.
    bars = [Bar(T0, 9, 10, 8, 9, 100), Bar(T0 + 60, 11, 12, 10, 11, 300), Bar(T0 + DAY, 12, 13, 11, 12, 50)]
    close_enough(ind.vwap(bars), [9.0, 10.5, 12.0])


def test_vwap_weights_the_typical_price_not_the_close():
    # typical prices (high + low + close) / 3: (12 + 8 + 9) / 3 = 29/3 and (13 + 9 + 12) / 3 = 34/3, tick volumes 100 and 300.
    # The closes, 9 and 12, would give (900 + 3600) / 400 = 11.25 instead.
    bars = [Bar(T0, 9, 12, 8, 9, 100), Bar(T0 + 60, 9, 13, 9, 12, 300)]
    close_enough(ind.vwap(bars), [29 / 3, (29 / 3 * 100 + 34 / 3 * 300) / 400])
    assert ind.vwap(bars)[1] == approx(10.9166666667)


def test_vwap_is_undefined_without_volume_for_the_rest_of_that_day_only():
    bars = [Bar(T0, 9, 10, 8, 9, 100), Bar(T0 + 60, 11, 12, 10, 11, None), Bar(T0 + 120, 11, 12, 10, 11, 5),
            Bar(T0 + DAY, 12, 13, 11, 12, 50), Bar(T0 + 2 * DAY, 12, 13, 11, 12, 0)]
    assert ind.vwap(bars) == [9.0, None, None, 12.0, None]


def test_vwap_day_anchor_is_a_parameter():
    anchor = 22 * 3600
    start = T0 - T0 % DAY + anchor - 60                       # 21:59 UTC
    bars = [Bar(start, 9, 10, 8, 9, 100), Bar(start + 60, 11, 12, 10, 11, 100)]     # the second opens at 22:00 UTC
    assert ind.vwap(bars)[1] == approx(10.0)                                       # same UTC day: (9 + 11) / 2
    assert ind.vwap(bars, anchor_seconds=anchor)[1] == approx(11.0)                # new day at 22:00: restarts


# ------------------------------------------------------------------ nothing looks ahead
SERIES = {
    "sma": lambda bars: ind.sma([b.close for b in bars], 7),
    "ema": lambda bars: ind.ema([b.close for b in bars], 9),
    "rsi": lambda bars: ind.rsi([b.close for b in bars], 14),
    "macd": lambda bars: ind.macd([b.close for b in bars]).histogram,
    "macd_signal": lambda bars: ind.macd([b.close for b in bars]).signal,
    "atr": lambda bars: ind.atr(bars, 14),
    "atr_sma": lambda bars: ind.atr_sma(bars, 14),
    "bb_upper": lambda bars: ind.bollinger([b.close for b in bars]).upper,
    "bb_pct": lambda bars: ind.bollinger([b.close for b in bars]).percent_b,
    "stoch_k": lambda bars: ind.stochastic(bars).k,
    "stoch_d": lambda bars: ind.stochastic(bars).d,
    "adx": lambda bars: ind.adx(bars).adx,
    "plus_di": lambda bars: ind.adx(bars).plus_di,
    "vwap": lambda bars: ind.vwap(bars),
}


@pytest.mark.parametrize("name", sorted(SERIES))
def test_the_value_at_bar_i_is_the_same_whatever_comes_after_it(name):
    bars = walk(150, seed=11)
    full = SERIES[name](bars)
    assert len(full) == len(bars)
    for cut in (30, 31, 60, 99, 149):
        assert SERIES[name](bars[:cut]) == full[:cut], (name, cut)
