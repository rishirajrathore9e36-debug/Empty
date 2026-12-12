# Indicator and market-structure formulas

This is the specification of `goldterm.analysis` (Stage 5). Every number the terminal reports about technical
analysis is computed by the code in that package from OHLC candles, using the formulas below. The AI agent must
quote these numbers and must never compute or invent its own readings.

## Rules the package follows

1. **Reproducible.** The same bars and the same parameters always give the same numbers. The parameters live in
   `AnalysisConfig` and `MtfConfig`, and the API echoes them with every answer (`parameters`,
   `analysis_parameters`).
2. **Never invented.** A value that cannot be computed yet (warm-up period, a window with no movement, missing
   volume) is `null`. It is never replaced by a default, a zero, or the previous value.
3. **No look-ahead.** The value at bar `t` uses bars `0..t` only. Every event (swing, break, gap, sweep and so on)
   carries the index of the bar at which it became known, and `Analysis.at(t)` reports only what was known by then.
4. **Pure.** The package uses the standard library only. It has no database, network, clock or settings, and it
   imports no other `goldterm` package. Tests read the source to enforce this.
5. **Conventions, not truths.** Where several definitions exist (RSI seeding, what a swing is, which candle is an
   order block) the one used is written down here. The structure rules say what prices did, mechanically. They do not
   say why, and they do not predict. Platforms that use the same names may draw different lines.

## Data

A `Bar` is one completed candle: open time in UTC epoch seconds, open, high, low, close, and optionally the broker's
tick volume. It is refused (never repaired) unless the values are finite, `low <= open <= high`,
`low <= close <= high` and volume is not negative. Times must strictly increase; gaps (weekends, closures) are normal.

Tick volume is the count of price changes the broker saw, not traded contracts. Anything built on it (VWAP) is an
approximation and says so.

The candles come from the market data layer, which stores a candle only when it is complete. `close_time` of a bar is
its open time plus the length of its timeframe.

## Indicators

In every formula, `t` is the bar index. "First value" is the first index with a number; before it the value is `null`.

### SMA(n)

Mean of the last `n` values. First value at index `n - 1`. `null` if any value in the window is `null`.

### EMA(n)

`alpha = 2 / (n + 1)`. The first value, at index `n - 1`, is the plain mean of the first `n` values (the TA-Lib
convention). After that `ema[t] = alpha * x[t] + (1 - alpha) * ema[t-1]`. Periods reported: 9, 20, 50, 100, 200.
Leading `null` values are allowed (the MACD signal line needs that); a `null` after the first real value is refused.

Example, `n = 3` on `1 2 3 4 5`: `alpha = 0.5`, seed `(1+2+3)/3 = 2`, then `0.5*4 + 0.5*2 = 3`, then `0.5*5 + 0.5*3 = 4`.

### RSI(n), Wilder, default 14

Changes `d[t] = close[t] - close[t-1]`, gains `max(d, 0)`, losses `max(-d, 0)`. The first averages (at index `n`) are the
plain means of the first `n` gains and losses. After that `avg = (avg * (n - 1) + new) / n`.
`RS = avg_gain / avg_loss` and `RSI = 100 - 100 / (1 + RS)`.

- First value at index `n` (it needs `n + 1` closes).
- `avg_loss = 0` and `avg_gain > 0` gives 100.
- `avg_loss = 0` and `avg_gain = 0` (no movement at all) gives `null`. The legacy scanner returns 100 here. This is
  the one documented difference, and it is tested. On every other series the two agree.

Example, `n = 3`, changes `+1 +1 -1 +2`: first averages gain `2/3`, loss `1/3`, `RS = 2`, `RSI = 100 - 100/3 = 66.67`;
next gain `(2/3*2 + 2)/3 = 10/9`, loss `(1/3*2)/3 = 2/9`, `RS = 5`, `RSI = 100 - 100/6 = 83.33`.

### MACD(fast, slow, signal), default (12, 26, 9)

`line = EMA(fast) - EMA(slow)` from index `slow - 1`. `signal = EMA(signal)` of the line, so its first value is at
index `slow + signal - 2` (33 by default). `histogram = line - signal`.

### True range and ATR(n), default 14

`TR[t] = max(high - low, |high - close[t-1]|, |low - close[t-1]|)`. The first bar has no previous close and uses
`high - low`, the same as the legacy exit tool.

- **Wilder ATR** (`atr.wilder`): first value at index `n - 1` is the mean of the first `n` true ranges, then
  `atr = (atr * (n - 1) + TR) / n`.
- **Simple-mean ATR** (`atr.sma`): the mean of the last `n` true ranges. This is what the legacy exit tool calls ATR.
  It is not Wilder's ATR. Both are reported and are never mixed in one comparison. The structure and regime rules
  below use the Wilder ATR.

Example, true ranges `2 2 3 3 4`, `n = 3`: Wilder `7/3`, `23/9`, `82/27`; simple mean `7/3`, `8/3`, `10/3`.

### Bollinger Bands(n, k), default (20, 2)

`middle = SMA(n)` of the closes. `sd` is the **population** standard deviation of the same `n` closes (divide by `n`,
not `n - 1`). `upper = middle + k * sd`, `lower = middle - k * sd`. `percent_b = (close - lower) / (upper - lower)`,
`null` when the bands coincide. `bandwidth = (upper - lower) / middle`, `null` when `middle` is 0. First value at
index `n - 1`. Checked against numpy in the tests.

### Stochastic(k, smooth, d), default (14, 3, 3)

Raw `%K = 100 * (close - lowest low of k bars) / (highest high - lowest low)`, `null` when the window is perfectly flat.
`%K` (reported as `k`) is the SMA(`smooth`) of raw `%K`. `%D` (reported as `d`) is the SMA(`d`) of `%K`.

### ADX(n), Wilder, default 14

`up = high - previous high`, `down = previous low - low`. `+DM = up` when `up > down` and `up > 0`, else 0.
`-DM = down` when `down > up` and `down > 0`, else 0. TR, +DM and -DM are each smoothed as `s = s - s/n + new`,
starting from the sum of bars `1..n`. `+DI = 100 * smoothed +DM / smoothed TR`, likewise `-DI`.
`DX = 100 * |+DI - -DI| / (+DI + -DI)`. ADX starts as the mean of DX over bars `n..2n-1` (so its first value is at index
`2n - 1`), then `adx = (adx * (n - 1) + DX) / n`. A window with no movement at all has DI = 0 and DX = 0.
The multi-timeframe report flags a timeframe as trending when ADX is at least 25.

### VWAP

Tick-volume weighted mean of the typical price `(high + low + close) / 3`, restarted every day. A day is 86400 seconds
counted from 00:00 UTC (the broker's day is not used). Reported only for timeframes of one hour or shorter; for longer
ones `applicable` is false and the value is `null`. `null` when any bar of the day so far has no volume or the day's
volume is zero. Because it uses tick volume it is an approximation of VWAP, not the real thing.

## Market structure

All of these use only confirmed information. A swing is not used until `strength` bars after it.

### Swing highs and lows

With strength `k` (default 3): bar `i` is a **swing high** when its high is strictly above the highs of the `k` bars
before it and at least the highs of the `k` bars after it. Of two equal highs side by side, the first one counts.
**Swing lows** mirror this (strictly below the `k` before, at most the `k` after). A swing is **confirmed** at bar
`i + k`, which is the first bar at which it may be used.

### Structure breaks: BOS and CHoCH

A bar whose **close** is above the latest confirmed swing high breaks structure upward. A close below the latest
confirmed swing low breaks it downward. A wick is not enough. Each swing is broken at most once, and at most one break
can happen on a bar. A break in the direction of the current trend is a **BOS** (break of structure). A break against
it is a **CHoCH** (change of character). The first break has no trend to go against and is a BOS. After a break the
trend is bullish (up break) or bearish (down break), and it stays so until the next break; before the first break it is
`null`.

### Swing pattern and state

From the last two confirmed swing highs and the last two confirmed swing lows: highs are `HH` (higher), `LH` (lower) or
`EH` (equal); lows are `HL`, `LL` or `EL`. The pattern is written `HH+HL`. The **state** is `bullish` for `HH+HL`,
`bearish` for `LH+LL`, and `consolidation` for anything else. Before two swings of each kind exist both are `null`.

### Order blocks

For an up break (BOS or CHoCH): find the lowest low between the broken swing and the breaking bar (ties: the earliest
bar). The **bullish order block** is the last down candle (close below open) at or before that bar, searching back to
just after the broken swing. Its zone is the candle's whole range, high to low. A down break gives the mirror image
(a **bearish** block: the last up candle at or before the highest high). If there is no candle of the right colour in
that stretch there is no block, and none is invented. A block is known at the breaking bar. It is **touched** at the
first later bar whose range enters the zone, and **broken** at the first later bar that closes beyond its far side (below
the bottom of a bullish block, above the top of a bearish one). The report lists blocks that are not yet broken.

### Fair value gaps

Three consecutive candles `t-2, t-1, t`. A **bullish** gap exists when `low[t] > high[t-2]`: the gap runs from `high[t-2]`
(bottom) to `low[t]` (top). A **bearish** gap exists when `high[t] < low[t-2]`: from `high[t]` (bottom) to `low[t-2]`
(top). It is known at bar `t`. Gaps smaller than `fvg_min_atr * ATR[t]` are ignored; with `fvg_min_atr = 0` every gap is
kept, and if the ATR is not yet defined while the filter is above 0, no gap is created. It is **touched** when a later bar's
range first enters it and **filled** when a later bar crosses the whole gap (a low at or below the bottom of a bullish
gap, a high at or above the top of a bearish one). The report lists gaps that are not yet filled.

### Liquidity sweeps

A bar sweeps a swing high when its high goes strictly above that confirmed swing high and its close is at or below it.
(A close above it is a structure break, not a sweep.) Swing lows mirror this. Only swings that no earlier bar has traded
beyond are candidates. A swing that a bar trades beyond is used up, whether it was swept or broken. One record is made
per bar and side, with the most extreme swept level, how far the wick went past it (`extent`), how many levels were
swept (`count`), and whether any of them is part of a known equal level (`of_equal_level`).

### Equal highs and lows

When a swing is confirmed, it pairs with the most recent earlier swing of the same kind that meets all of these
conditions: the two are within `eq_lookback_bars` bars of each other; their prices differ by at most
`eq_tolerance_atr * ATR` (the ATR of the confirming bar, and no pair is made if it is undefined); and no bar between
them traded beyond the more extreme of the two. The **level** is the higher of two highs or the lower of two lows. The level is known at the confirming bar and is
**consumed** by the first later bar that trades beyond it. The report lists levels not yet consumed.

### Dealing range, premium and discount

The range runs from the latest confirmed swing low to the latest confirmed swing high, when the high is above the low.
`equilibrium = (high + low) / 2` and `position = (close - low) / (high - low)`. The zone is **premium** when the close is
above equilibrium, **discount** when below, and **equilibrium** when equal. Position is not clamped: it is above 1 or
below 0 when the close is outside the range.

### Previous day and previous week levels

These come from the broker's own daily candles. The broker's day does not start at 00:00 UTC (for a server on UTC+2 it
starts at 22:00 UTC the day before) and the offset can change with daylight saving, so the day a candle belongs to is
read from the candle's own open time: the nearest midnight of the broker's clock. Weeks run Monday to Sunday on that
clock. Only daily candles that were complete at the moment of the report are used.

- **Previous day:** the newest complete daily candle. A complete candle is at least a nominal day older than the report,
  so it always belongs to an earlier broker day than the report's day. `days_back` says how many days ago that was:
  1 on a normal weekday, 3 on a Monday.
- **Previous week:** the highest high and lowest low of the complete daily candles of the week before the report's
  week. `week_candles` says how many candles that was (5 in a full week, fewer in a holiday week) and
  `week_first_candle_open` is the open time of the first, so the week used can be checked. At a weekend the week that
  just ended counts as the current week, so "previous week" is the one before it. With no earlier week in the data the
  week levels are `null`; the week in progress is never used.

## Volatility regime and breakouts

**Regime.** `ratio = ATR[t] / mean(ATR[t-w+1 .. t])` with `w = vol_mean_window` (default 50), using the Wilder ATR. It
needs the ATR to exist for the whole window and the mean to be above 0, otherwise it is `null`. The label is
`expansion` when `ratio >= 1.25`, `contraction` when `ratio <= 0.75`, otherwise `normal`.

**Breakout.** Bar `t` closes above the highest high (or below the lowest low) of the previous `breakout_window` bars
(default 20, not counting `t`). Only the first bar of a run of such closes in one direction is recorded; its level is that
prior extreme. **Failed breakout:** within the next `breakout_fail_bars` bars (default 3) a close comes back to the
level or inside it. It is recorded at the failing bar. A breakout that has not failed and whose window is not over yet is
neither confirmed nor failed; the report does not call it either.

## Multi-timeframe report

Roles: D1 overall direction, H4 major structure and price zones, H1 intraday bias, M15 setup identification, M5 entry
confirmation. Weights are configurable (`GT_MTF_WEIGHTS`); the defaults are D1 0.30, H4 0.25, H1 0.20, M15 0.15, M5 0.10,
and only their ratio matters.

**One vote per family, not per indicator.** Indicators built from the same closes move together, so agreeing indicators
are not independent confirmation. Each timeframe gets at most three votes:

| Family | Members | Member value |
|---|---|---|
| trend | EMA stack, MACD histogram | EMA stack: +1 if close > EMA20 > EMA50, -1 if close < EMA20 < EMA50, else 0. MACD: sign of the histogram |
| momentum | RSI, Stochastic | RSI: +1 above 55, -1 below 45, else 0. Stochastic: +1 if %K > %D, -1 if below, else 0 |
| structure | swing-pattern state, last structure break | state: +1 bullish, -1 bearish, 0 consolidation. Break: +1 if the trend is bullish, -1 if bearish |

Within a family the members that exist must agree to cast a vote; if they disagree the family votes 0. A family with no
member available does not vote (`null`). Bollinger Bands, ATR, ADX and VWAP measure volatility, strength or location,
not direction, so they are reported but never vote.

**Bias of a timeframe.** `score` is the mean of the votes cast. Fewer than `min_families` (default 2) votes gives
`insufficient_data`. Otherwise the bias is `bullish` at a score of `bias_threshold` (default 0.4) or more, `bearish` at
minus that or less, else `neutral`.

**Overall.** The weighted mean of the timeframe scores, over the timeframes that have a score (a timeframe with no usable
data is left out and the remaining weights are used as they are). `agreement` is the share of that weight whose bias equals
the overall verdict (`null` when the verdict is neutral). **Conflicts** list every pair of timeframes with opposite
directional biases, higher timeframe first. `aligned` is true only when at least two timeframes have a directional bias and
none conflict.

**Setup.** The latest M15 liquidity sweep within `setup_lookback_bars` (default 12): a sweep of lows is a bullish setup, a
sweep of highs a bearish one. It is **confirmed** by an M5 structure break (BOS or CHoCH) in the same direction whose
candle opens at or after the moment the M15 sweep candle closed; until then it is `awaiting_confirmation`. Without M15
candles the setup is `unavailable`, with no sweep in the window `none`.

**Assessment.** The one-sentence summary is built only from fixed templates filled in with the measured facts. Its `code` is
one of `insufficient_data`, `bias_only`, `no_setup`, `setup_with_bias_confirmed`, `setup_with_bias_awaiting`,
`setup_neutral_bias_confirmed`, `setup_neutral_bias_awaiting`, `setup_against_bias_confirmed`,
`setup_against_bias_awaiting`. It describes what was measured. It is not trade advice and the risk engine never reads it.

## What a report at bar t contains

`Analysis.at(t)` returns `as_of` (index, open time, close time), `bars_used`, `close`, `indicators` (`ema` by period,
`rsi`, `macd`, `atr`, `bollinger`, `stochastic`, `adx`, `vwap`), `structure` (`state`, `pattern`, `trend`,
`last_swing_high`, `last_swing_low`, `last_break`, `recent_breaks`, `dealing_range`, `open_fair_value_gaps`,
`open_order_blocks`, `recent_sweeps`, `equal_levels`), `regime` (`volatility`, `atr_ratio`, `breakout`,
`failed_breakout`) and `parameters`. "Recent" means within `recent_bars` bars (default 50). Each list shows at most
`listed` items (default 5), newest last.

## Parameters

| Name | Default | Meaning |
|---|---|---|
| `ema_periods` | 9, 20, 50, 100, 200 | EMA periods reported |
| `rsi_period` | 14 | RSI period |
| `macd` | 12, 26, 9 | fast, slow, signal |
| `atr_period` | 14 | ATR period (both kinds) |
| `bollinger_period`, `bollinger_k` | 20, 2.0 | window and width in standard deviations |
| `stochastic` | 14, 3, 3 | lookback, smoothing of %K, smoothing for %D |
| `adx_period` | 14 | ADX period |
| `swing_strength` | 3 | bars on each side of a swing |
| `eq_tolerance_atr` | 0.1 | equal levels: price difference allowed, in ATRs |
| `eq_lookback_bars` | 200 | how far back an earlier swing can pair into an equal level |
| `fvg_min_atr` | 0.1 | ignore fair value gaps smaller than this many ATRs (0 keeps all) |
| `breakout_window`, `breakout_fail_bars` | 20, 3 | breakout lookback and failure window |
| `vol_mean_window`, `vol_expansion`, `vol_contraction` | 50, 1.25, 0.75 | volatility regime |
| `recent_bars`, `listed` | 50, 5 | how far back "recent" reaches, and list length in a report |
| `GT_MTF_WEIGHTS` | D1:0.30,H4:0.25,H1:0.20,M15:0.15,M5:0.10 | timeframe weights |
| `bias_threshold`, `min_families` | 0.4, 2 | bias cut-off and the votes needed |
| `setup_lookback_bars` | 12 | how recent an M15 sweep must be |

These defaults are conventions chosen for reproducibility. They are not claims that these settings are profitable.
Nothing in this stage has been tuned on market data.

## Known limits

- **Not real-market validated yet.** The rules are tested on hand-built price paths, random walks and an independent
  implementation (the legacy RSI and ATR, numpy for Bollinger). They have not yet been run over a long history of real
  broker candles from the terminal. The dashboard draws them (Live market chart, Analysis page) but that has only been checked against the test double and synthetic candles.
- **Definitions vary.** Order blocks, fair value gaps, liquidity sweeps, BOS and CHoCH have no single standard
  definition. The ones above are mechanical choices. Other platforms will show different levels under the same names.
- **Tick volume.** VWAP uses the broker's tick volume and the UTC day. Treat it as an approximation.
- **Broker day after a clock change.** The broker day of the report moment is read with the offset of the newest complete
  daily candle. For the first trading day after the broker moves its clock, that offset is out of date. Within an hour
  of server midnight on that day, the report can read the day one day early or late (`days_back` off by one), and in the
  first hour after the weekly open that follows a change that moved the clock forward, the week can be read one week
  early. The levels are right at every other time. A test pins this behaviour.
- **Offsets assumed in old history.** Candles stored with an `assumed` offset can have shifted times. The API names them
  in `warnings` and `assumed_offset_bars`.
- **Not decisions.** Nothing here approves, sizes or sends an order. The analysis has no import path to the risk engine,
  the execution side, the safety kernel or the AI side (`tests/test_layering.py`). The risk engine and execution are not
  built yet, so nothing yet reads these numbers except the three read-only endpoints (one timeframe, all timeframes, and the chart overlay) and the dashboard pages that show them.

## Where each rule is tested

| Area | Tests |
|---|---|
| Bars, indicators, hand-computed values, legacy agreement, numpy cross-check | `tests/test_analysis_indicators.py` |
| Swings, breaks, order blocks, gaps, sweeps, equal levels, premium and discount, up/down symmetry, price level and unit invariance | `tests/test_analysis_structure.py` |
| Volatility regime, breakouts, previous day and week levels (including clock changes), votes, weights, setup, assessment | `tests/test_analysis_regime_levels_mtf.py` |
| No look-ahead: garbage after any bar changes nothing at or before it; prefix equality; leaky versions are caught; purity | `tests/test_analysis_poison.py` |
| Package layering (imports nothing from the rest of the terminal) | `tests/test_layering.py` |
| Wiring: every snapshot value is the series value at that bar, made with its own setting; structure and regime run on Wilder's ATR; bars that do not exist and bad timeframe lengths are refused; VWAP only up to one hour | `tests/test_analysis_engine.py` |
| Endpoints, missing and invalid data, weights setting | `tests/test_api_analysis.py`, `tests/test_config_analysis.py` |

## How the tests themselves were checked

`python3 terminal/scripts/mutation_check_analysis.py` damages one formula or rule at a time in a scratch copy, the way a
plausible bug would (a wrong smoothing constant, a wick used where a close is needed, a value read from a later bar, a
flipped sign, a boundary moved by one), and runs the analysis tests. A damaged copy that still passes is reported as
SURVIVED, which means a rule has no test that pins it. It also adds a file that reads the clock, uses random numbers,
opens a file or imports another part of the terminal and checks that the architecture tests refuse it.

Result on 2026-12-12: all 293 damaged copies were caught (286 changes to formulas, rules and the chart overlay
numbers, plus the 7 files above). On 2026-12-07, before the chart overlay existed, all 273 were caught (266 changes
plus the 7 files). The first full run had found 36 rules that no test pinned; each got a test. Two later survivors were not
test gaps: one change could not alter behaviour (it needed a state the code cannot reach) and was dropped from the
list with a comment saying why, and the other exposed a dead search in the previous-day code, which was deleted
after a comparison over 48,000 generated cases showed identical results before and after.

This shows the tests notice those changes. It does not show that the definitions are the ones you would draw by
hand on your chart, and it says nothing about real broker candles, which the terminal has not yet been run on.
