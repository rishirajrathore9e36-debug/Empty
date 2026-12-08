"""Break each formula and rule of the Stage 5 analysis code in a scratch copy and check that the tests notice.

Usage: python3 terminal/scripts/mutation_check_analysis.py [--dry] [--shard=I/N] [NAME_SUBSTRING ...]
  --dry         only check that every mutation still matches the source exactly once
  --shard=I/N   run every Nth mutation starting at I (run shards side by side)
  names         run only the mutations whose name contains one of the given words

Each mutation changes one expression the way a plausible bug would (a wrong smoothing constant, a
wick used where a close is needed, a look-ahead, a flipped sign) and runs only the analysis tests.
A mutation that no longer matches the source exactly once is reported as BAD MUTATION: the code moved,
so update the old/new strings below. A SURVIVED line means a rule has no test that pins it.
terminal/scripts/mutation_check.py does the same for the safety-critical code.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
SCR = pathlib.Path(tempfile.gettempdir()) / ("goldterm-mutation-check-analysis-%d" % os.getpid())

# the quick files first, the slow look-ahead file last, so most breakages stop the run early
TESTS = ["tests/test_analysis_indicators.py", "tests/test_analysis_structure.py",
         "tests/test_analysis_regime_levels_mtf.py", "tests/test_analysis_engine.py", "tests/test_api_analysis.py",
         "tests/test_config_analysis.py", "tests/test_layering.py", "tests/test_analysis_poison.py"]

IND = "goldterm/analysis/indicators.py"
BARS = "goldterm/analysis/bars.py"
ENG = "goldterm/analysis/engine.py"
STR = "goldterm/analysis/structure.py"
REG = "goldterm/analysis/regime.py"
LVL = "goldterm/analysis/levels.py"
MTF = "goldterm/analysis/mtf.py"
API = "goldterm/api/analysis.py"
CFG = "goldterm/config.py"

RSI_SMOOTH = "return None if avg_gain == 0 else 100.0"
TR_MAX = "tr = max(tr, abs(b.high - prev), abs(b.low - prev))"
BODY_MAX = "return OrderBlock(direction, t, found, b.high, b.low, b.open, b.close, brk.kind)"
UP_BLOCK = "found = next((j for j in range(m, s, -1) if bars[j].close < bars[j].open), None)"
DOWN_BLOCK = "found = next((j for j in range(m, s, -1) if bars[j].close > bars[j].open), None)"
FVG_KEEP = "keep = atr[t] is not None and size >= cfg.fvg_min_atr * atr[t]"
SWEEP_CLOSE = 'if (bar.close <= s.price) if side == "high" else (bar.close >= s.price):'
SWEEP_WINDOW = "sweeps = [s for s in res.sweeps if floor < s.index <= t]"
BREAK_BACK = 'back = bars[f].close <= level if direction == "up" else bars[f].close >= level'
FAIL_RANGE = "min(t + cfg.breakout_fail_bars, n - 1) + 1"
BREAKOUT_RANGE = "prior = bars[t - w:t]"
LEVEL_SHIFT = "return ((-(open_time % DAY) + DAY // 2) % DAY) - DAY // 2"
WEEK_ID = "return (day_id + 3) // 7"
WEEK_BACK = "week = _week_id(current) - 1"
DONE = "done = [b for b in daily if b.time + DAY <= as_of]"
RSI_VOTE = 'momentum["rsi"] = 1 if ind["rsi"] > RSI_BULL else -1 if ind["rsi"] < RSI_BEAR else 0'
EMA_STACK = 'trend["ema_stack"] = 1 if close > e20 > e50 else -1 if close < e20 < e50 else 0'
WEIGHT_OK = "or not math.isfinite(weight) or weight <= 0:"
CONFIRM_OPEN = "c.bars[b.index].time >= closed_at:"
CONFIRM_ORDER = "if STEP_SECONDS[self.confirm_timeframe] >= STEP_SECONDS[self.setup_timeframe]:"
THRESHOLD_RANGE = "0 < self.bias_threshold <= 1"
SETUP_WINDOW = "if t - cfg.setup_lookback_bars < s.index <= t]"
LIMIT_MULTI = "def multi_timeframe(limit: int = Query(default=500, ge=1, le=5000)"

MUTATIONS = [
    # ---------------------------------------------------------------- input validation
    ("a bar may close outside its range", BARS, "if not (l <= o <= h and l <= c <= h):", "if not (l <= o <= h):"),
    ("a bar may open outside its range", BARS, "if not (l <= o <= h and l <= c <= h):", "if not (l <= c <= h):"),
    ("bar times may repeat", BARS, "if bars[i].time <= bars[i - 1].time:", "if bars[i].time < bars[i - 1].time:"),
    ("bar times may go backwards", BARS, "if bars[i].time <= bars[i - 1].time:", "if False:"),
    ("negative volume is accepted", BARS, 'if self.volume is not None and (_finite("volume", self.volume) < 0):', "if False:"),
    ("infinite prices are accepted", BARS,
     "if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):",
     "if isinstance(value, bool) or not isinstance(value, (int, float)):"),
    ("candles lose their tick volume", BARS, 'r["close"], r.get("tick_volume"))', 'r["close"], None)'),
    # ---------------------------------------------------------------- indicators
    ("SMA divides by the wrong count", IND, "out[i] = sum(window) / n", "out[i] = sum(window) / len(values)"),
    ("indicators accept a gap inside a series", IND, "if any(x is None for x in values[i:]):", "if False:"),
    ("EMA smoothing factor is 2/n", IND, "alpha = 2.0 / (n + 1)", "alpha = 2.0 / n"),
    ("EMA is not seeded with the mean of the first n", IND,
     "prev = sum(values[start:seed_at + 1]) / n", "prev = values[seed_at]"),
    ("EMA starts one value late", IND, "seed_at = start + n - 1", "seed_at = start + n"),
    ("RSI gain average is a simple mean", IND,
     "avg_gain = (avg_gain * (n - 1) + gains[j]) / n", "avg_gain = sum(gains[j - n + 1:j + 1]) / n"),
    ("RSI loss average is a simple mean", IND,
     "avg_loss = (avg_loss * (n - 1) + losses[j]) / n", "avg_loss = sum(losses[j - n + 1:j + 1]) / n"),
    ("RSI of a window with no movement reads 100", IND, RSI_SMOOTH, "return 100.0"),
    ("RSI is undefined when there are only gains", IND, RSI_SMOOTH, "return None"),
    ("RSI seed reads the wrong losses", IND,
     "avg_gain, avg_loss = sum(gains[:n]) / n, sum(losses[:n]) / n",
     "avg_gain, avg_loss = sum(gains[:n]) / n, sum(losses[1:n + 1]) / n"),
    ("RSI formula is inverted", IND, "return 100 - 100 / (1 + avg_gain / avg_loss)", "return 100 / (1 + avg_gain / avg_loss)"),
    ("MACD signal is a simple mean", IND, "sig = ema(line, signal)", "sig = sma(line, signal)"),
    ("MACD histogram has the wrong sign", IND, "else m - s for m, s in zip(line, sig)]", "else s - m for m, s in zip(line, sig)]"),
    ("MACD line is slow minus fast", IND,
     "line = [None if a is None or b is None else a - b for a, b in zip(fast_ema, slow_ema)]",
     "line = [None if a is None or b is None else b - a for a, b in zip(fast_ema, slow_ema)]"),
    ("true range ignores the low against the previous close", IND, TR_MAX, "tr = max(tr, abs(b.high - prev))"),
    ("true range ignores the high against the previous close", IND, TR_MAX, "tr = max(tr, abs(b.low - prev))"),
    ("true range measures gaps from the previous open", IND, "prev = b.close", "prev = b.open"),
    ("ATR starts from the wrong true ranges", IND, "value = sum(tr[:n]) / n", "value = sum(tr[1:n + 1]) / n"),
    ("ATR smoothing is not Wilder's", IND, "value = (value * (n - 1) + tr[i]) / n", "value = (value + tr[i]) / 2"),
    ("the simple-mean ATR is Wilder's ATR", IND, "return sma(true_range(bars), n)", "return atr(bars, n)"),
    ("Bollinger uses the sample standard deviation", IND,
     "sd = math.sqrt(sum((x - mid) ** 2 for x in window) / n)",
     "sd = math.sqrt(sum((x - mid) ** 2 for x in window) / (n - 1))"),
    ("Bollinger %B is measured from the middle band", IND,
     "pct[i] = (closes[i] - lower[i]) / (upper[i] - lower[i])", "pct[i] = (closes[i] - mid) / (upper[i] - lower[i])"),
    ("Bollinger bandwidth is divided by the close", IND,
     "width[i] = (upper[i] - lower[i]) / mid", "width[i] = (upper[i] - lower[i]) / closes[i]"),
    ("Bollinger bands ignore k", IND,
     "middle[i], upper[i], lower[i] = mid, mid + k * sd, mid - k * sd",
     "middle[i], upper[i], lower[i] = mid, mid + sd, mid - sd"),
    ("stochastic is measured from the high", IND,
     "raw[i] = 100.0 * (bars[i].close - low) / (high - low)", "raw[i] = 100.0 * (high - bars[i].close) / (high - low)"),
    ("stochastic %K is not smoothed", IND, "slow = sma(raw, smooth)", "slow = raw"),
    ("stochastic %D averages the raw line", IND,
     "return Stochastic(slow, sma(slow, d))", "return Stochastic(slow, sma(raw, d))"),
    ("stochastic divides by zero on a flat window", IND,
     "        if high > low:\n            raw[i] =", "        if True:\n            raw[i] ="),
    ("stochastic window is one bar short", IND, "window = bars[i - k + 1:i + 1]", "window = bars[i - k + 2:i + 1]"),
    ("ADX first value is one bar late", IND, "first = 2 * n - 1", "first = 2 * n"),
    ("ADX counts every up move as directional", IND,
     "pdm[i] = up if (up > down and up > 0) else 0.0", "pdm[i] = up if up > 0 else 0.0"),
    ("ADX counts every down move as directional", IND,
     "mdm[i] = down if (down > up and down > 0) else 0.0", "mdm[i] = down if down > 0 else 0.0"),
    ("ADX smooths true range without decay", IND, "s_tr = s_tr - s_tr / n + tr[i]", "s_tr = s_tr + tr[i]"),
    ("ADX DX has no absolute value", IND,
     "dx[i] = 0.0 if p + m == 0 else 100.0 * abs(p - m) / (p + m)",
     "dx[i] = 0.0 if p + m == 0 else 100.0 * (p - m) / (p + m)"),
    ("ADX seed is a single DX value", IND, "value = sum(dx[n:first + 1]) / n", "value = dx[first]"),
    ("ADX smoothing is not Wilder's", IND, "value = (value * (n - 1) + dx[i]) / n", "value = (value + dx[i]) / 2"),
    ("ADX true range omits the gap from the previous close", IND,
     "tr[i] = max(bars[i].high - bars[i].low, abs(bars[i].high - prev_close), abs(bars[i].low - prev_close))",
     "tr[i] = bars[i].high - bars[i].low"),
    ("VWAP never restarts", IND, "this_day = (b.time - anchor_seconds) // 86400", "this_day = 0"),
    ("VWAP is shown when a bar of the day has no volume", IND,
     "out.append(weighted / total if complete and total > 0 else None)", "out.append(weighted / total if total > 0 else None)"),
    ("VWAP weights the close, not the typical price", IND,
     "weighted += (b.high + b.low + b.close) / 3.0 * b.volume", "weighted += b.close * b.volume"),
    ("VWAP ignores the volume", IND,
     "weighted += (b.high + b.low + b.close) / 3.0 * b.volume\n            total += b.volume",
     "weighted += (b.high + b.low + b.close) / 3.0\n            total += 1.0"),
    # ---------------------------------------------------------------- engine and snapshot
    ("VWAP is shown for every timeframe", ENG,
     "use_vwap = step_seconds is not None and step_seconds <= VWAP_MAX_STEP_SECONDS", "use_vwap = True"),
    ("VWAP is shown for four hour bars", ENG, "step_seconds <= VWAP_MAX_STEP_SECONDS", "step_seconds <= 14400"),
    ("the snapshot reads the last bar's RSI", ENG, '"rsi": self.rsi[t],', '"rsi": self.rsi[-1],'),
    ("the snapshot reads the last bar's ADX", ENG,
     '"adx": {"adx": a.adx[t], "plus_di": a.plus_di[t]', '"adx": {"adx": a.adx[-1], "plus_di": a.plus_di[t]'),
    ("the snapshot counts every bar as used", ENG, '"bars_used": t + 1,', '"bars_used": n,'),
    ("an index past the end is accepted", ENG, "or not 0 <= t < n:", "or not 0 <= t <= n:"),
    ("a bar's close time ignores the timeframe length", ENG,
     '"close_time": None if step is None else bar.time + step', '"close_time": None if step is None else bar.time'),
    ("bad timeframe lengths are accepted", ENG,
     "if step_seconds is not None and (isinstance(step_seconds, bool) or not isinstance(step_seconds, int) or step_seconds < 1):",
     "if False:"),
    ("the simple-mean ATR is reported twice", ENG,
     '"atr": {"wilder": self.atr[t], "sma": self.atr_sma[t]},', '"atr": {"wilder": self.atr[t], "sma": self.atr[t]},'),
    ("the stochastic report swaps K and D", ENG,
     '"stochastic": {"k": s.k[t], "d": s.d[t]},', '"stochastic": {"k": s.d[t], "d": s.k[t]},'),
    ("structure and regime use the simple-mean ATR", ENG, "atr = ind.atr(bars, cfg.atr_period)", "atr = ind.atr_sma(bars, cfg.atr_period)"),
    ("RSI uses the ATR period", ENG, "rsi=ind.rsi(closes, cfg.rsi_period),", "rsi=ind.rsi(closes, cfg.atr_period),"),
    ("ADX uses the RSI period", ENG, "adx=ind.adx(bars, cfg.adx_period),", "adx=ind.adx(bars, cfg.rsi_period),"),
    ("the simple-mean ATR uses the RSI period", ENG, "atr_sma=ind.atr_sma(bars, cfg.atr_period),", "atr_sma=ind.atr_sma(bars, cfg.rsi_period),"),
    ("MACD ignores its settings", ENG, "macd=ind.macd(closes, *cfg.macd),", "macd=ind.macd(closes),"),
    ("Bollinger ignores its width setting", ENG,
     "bollinger=ind.bollinger(closes, cfg.bollinger_period, cfg.bollinger_k),", "bollinger=ind.bollinger(closes, cfg.bollinger_period),"),
    ("the stochastic ignores its settings", ENG, "stochastic=ind.stochastic(bars, *cfg.stochastic),", "stochastic=ind.stochastic(bars),"),
    ("an EMA period is off by one", ENG, "ema={p: ind.ema(closes, p) for p in cfg.ema_periods},", "ema={p: ind.ema(closes, p + 1) for p in cfg.ema_periods},"),
    ("the snapshot hides the settings used", ENG, '"parameters": asdict(self.config),', '"parameters": {},'),
    # ---------------------------------------------------------------- swings and structure breaks
    ("a swing high needs only >= the bars before", STR,
     "all(high > bars[j].high for j in range(i - k, i))", "all(high >= bars[j].high for j in range(i - k, i))"),
    ("a swing high needs to beat the bars after", STR,
     "all(high >= bars[j].high for j in range(i + 1, i + k + 1))", "all(high > bars[j].high for j in range(i + 1, i + k + 1))"),
    ("a swing low needs only <= the bars before", STR,
     "all(low < bars[j].low for j in range(i - k, i))", "all(low <= bars[j].low for j in range(i - k, i))"),
    ("a swing low needs to beat the bars after", STR,
     "all(low <= bars[j].low for j in range(i + 1, i + k + 1))", "all(low < bars[j].low for j in range(i + 1, i + k + 1))"),
    ("a swing high ignores the farthest bar on its left", STR,
     "all(high > bars[j].high for j in range(i - k, i))", "all(high > bars[j].high for j in range(i - k + 1, i))"),
    ("a swing low ignores the farthest bar on its left", STR,
     "all(low < bars[j].low for j in range(i - k, i))", "all(low < bars[j].low for j in range(i - k + 1, i))"),
    ("a swing high is known at its own bar", STR, 'out.append(Swing("high", i, high, i + k))', 'out.append(Swing("high", i, high, i))'),
    ("a swing low is known at its own bar", STR, 'out.append(Swing("low", i, low, i + k))', 'out.append(Swing("low", i, low, i))'),
    ("a wick above a swing high breaks structure", STR,
     "and not high_broken and bar.close > last_high.price:", "and not high_broken and bar.high > last_high.price:"),
    ("a wick below a swing low breaks structure", STR,
     "and not low_broken and bar.close < last_low.price:", "and not low_broken and bar.low < last_low.price:"),
    ("the first up break is a change of character", STR,
     'Break("CHoCH" if trend == "bearish" else "BOS", "up",', 'Break("CHoCH" if trend != "bullish" else "BOS", "up",'),
    ("the first down break is a change of character", STR,
     'Break("CHoCH" if trend == "bullish" else "BOS", "down",', 'Break("CHoCH" if trend != "bearish" else "BOS", "down",'),
    ("BOS and CHoCH are swapped for up breaks", STR,
     'Break("CHoCH" if trend == "bearish" else "BOS", "up",', 'Break("BOS" if trend == "bearish" else "CHoCH", "up",'),
    ("BOS and CHoCH are swapped for down breaks", STR,
     'Break("CHoCH" if trend == "bullish" else "BOS", "down",', 'Break("BOS" if trend == "bullish" else "CHoCH", "down",'),
    ("a swing high is broken again and again", STR, 'high_broken, trend = True, "bullish"', 'high_broken, trend = False, "bullish"'),
    ("a swing low is broken again and again", STR, 'low_broken, trend = True, "bearish"', 'low_broken, trend = False, "bearish"'),
    # Not listed on purpose: turning the `elif` of the down break into an `if` changes nothing. One close cannot be above
    # an unbroken swing high and below an unbroken swing low at once (a swing low above a swing high is only possible
    # after a close beyond that high has already broken it), and 4500 random, tie-heavy and gappy series gave identical
    # results with and without it.
    ("a new swing high is not armed for breaking", STR, "last_high, high_broken = s, False", "last_high = s"),
    ("a new swing low is not armed for breaking", STR, "last_low, low_broken = s, False", "last_low = s"),
    # ---------------------------------------------------------------- order blocks
    ("the block of an up break is an up candle", STR, UP_BLOCK,
     "found = next((j for j in range(m, s, -1) if bars[j].close > bars[j].open), None)"),
    ("the block of a down break is a down candle", STR, DOWN_BLOCK,
     "found = next((j for j in range(m, s, -1) if bars[j].close < bars[j].open), None)"),
    ("the block tie goes to the later low", STR,
     "m = min(range(s + 1, t + 1), key=lambda j: (bars[j].low, j))", "m = min(range(s + 1, t + 1), key=lambda j: (bars[j].low, -j))"),
    ("the block tie goes to the later high", STR,
     "m = max(range(s + 1, t + 1), key=lambda j: (bars[j].high, -j))", "m = max(range(s + 1, t + 1), key=lambda j: (bars[j].high, j))"),
    ("the block search reaches the swing candle (up)", STR, UP_BLOCK,
     "found = next((j for j in range(m, s - 1, -1) if bars[j].close < bars[j].open), None)"),
    ("the block search reaches the swing candle (down)", STR, DOWN_BLOCK,
     "found = next((j for j in range(m, s - 1, -1) if bars[j].close > bars[j].open), None)"),
    ("the block search starts at the break bar (up)", STR, UP_BLOCK,
     "found = next((j for j in range(t, s, -1) if bars[j].close < bars[j].open), None)"),
    ("the block search starts at the break bar (down)", STR, DOWN_BLOCK,
     "found = next((j for j in range(t, s, -1) if bars[j].close > bars[j].open), None)"),
    ("a block is known before the break that created it", STR, BODY_MAX,
     "return OrderBlock(direction, found, found, b.high, b.low, b.open, b.close, brk.kind)"),
    ("a block zone is the body only", STR, BODY_MAX,
     "return OrderBlock(direction, t, found, max(b.open, b.close), min(b.open, b.close), b.open, b.close, brk.kind)"),
    ("a bullish block is broken by a wick", STR,
     "touched, broken = bar.low <= block.top, bar.close < block.bottom", "touched, broken = bar.low <= block.top, bar.low < block.bottom"),
    ("a bearish block is broken by a wick", STR,
     "touched, broken = bar.high >= block.bottom, bar.close > block.top", "touched, broken = bar.high >= block.bottom, bar.high > block.top"),
    ("a block is never broken", STR,
     "            if broken:\n                block.broken_at = t", "            if False:\n                block.broken_at = t"),
    # ---------------------------------------------------------------- fair value gaps
    ("a bullish gap needs only an equal edge", STR, "if bar.low > first.high:", "if bar.low >= first.high:"),
    ("a bearish gap needs only an equal edge", STR, "elif bar.high < first.low:", "elif bar.high <= first.low:"),
    ("small gaps are kept", STR, FVG_KEEP, "keep = True"),
    ("a gap exactly at the size limit is dropped", STR, FVG_KEEP,
     "keep = atr[t] is not None and size > cfg.fvg_min_atr * atr[t]"),
    ("a gap is measured against the final ATR", STR, FVG_KEEP,
     "keep = atr[-1] is not None and size >= cfg.fvg_min_atr * atr[-1]"),
    ("a bullish gap is filled when touched", STR,
     "touched, filled = bar.low <= gap.top, bar.low <= gap.bottom", "touched, filled = bar.low <= gap.top, bar.low <= gap.top"),
    ("a bearish gap is filled when touched", STR,
     "touched, filled = bar.high >= gap.bottom, bar.high >= gap.top", "touched, filled = bar.high >= gap.bottom, bar.high >= gap.bottom"),
    ("a gap is never filled", STR,
     "            if filled:\n                gap.filled_at = t", "            if False:\n                gap.filled_at = t"),
    # ---------------------------------------------------------------- liquidity sweeps
    ("a close beyond the level counts as a sweep", STR, SWEEP_CLOSE, "if True:"),
    ("a touch of the level counts as a sweep", STR,
     'beyond = bar.high > s.price if side == "high" else bar.low < s.price',
     'beyond = bar.high >= s.price if side == "high" else bar.low <= s.price'),
    ("a swept level stays open", STR, "pool.remove(s)", "pass"),
    ("the sweep reports the nearest level, not the farthest", STR,
     'far = max(swept, key=lambda s: s.price) if side == "high" else min(swept, key=lambda s: s.price)',
     'far = min(swept, key=lambda s: s.price) if side == "high" else max(swept, key=lambda s: s.price)'),
    ("the sweep extent has the wrong sign for lows", STR,
     'extent = bar.high - far.price if side == "high" else far.price - bar.low',
     'extent = bar.high - far.price if side == "high" else bar.low - far.price'),
    ("the sweep counts one level only", STR,
     "res.sweeps.append(Sweep(side, t, far.price, far.index, extent, len(swept),",
     "res.sweeps.append(Sweep(side, t, far.price, far.index, extent, 1,"),
    ("sweeps forget equal levels", STR, "any((side, s.index) in eq_members for s in swept)))", "False))"),
    # ---------------------------------------------------------------- equal highs and lows
    ("equal levels ignore the tolerance", STR,
     "                    if abs(earlier.price - s.price) > tolerance:\n                        continue",
     "                    if False:\n                        continue"),
    ("equal levels reject a difference exactly at the tolerance", STR,
     "if abs(earlier.price - s.price) > tolerance:", "if abs(earlier.price - s.price) >= tolerance:"),
    ("equal levels have no lookback limit", STR,
     "                    if s.index - earlier.index > cfg.eq_lookback_bars:\n                        break",
     "                    if False:\n                        break"),
    ("equal highs are paired across a higher high", STR, "clear = all(b.high <= level for b in between)", "clear = True"),
    ("equal lows are paired across a lower low", STR, "clear = all(b.low >= level for b in between)", "clear = True"),
    ("an equal-highs level is the lower of the two", STR, "level = max(earlier.price, s.price)", "level = min(earlier.price, s.price)"),
    ("an equal-lows level is the higher of the two", STR, "level = min(earlier.price, s.price)", "level = max(earlier.price, s.price)"),
    ("equal levels are never consumed", STR,
     'if (bar.high > eq.level) if eq.side == "high" else (bar.low < eq.level):', "if False:"),
    ("an equal level is consumed by touching it", STR,
     'if (bar.high > eq.level) if eq.side == "high" else (bar.low < eq.level):',
     'if (bar.high >= eq.level) if eq.side == "high" else (bar.low <= eq.level):'),
    ("equal levels use the final ATR", STR,
     "tolerance = None if atr[t] is None else cfg.eq_tolerance_atr * atr[t]",
     "tolerance = None if atr[-1] is None else cfg.eq_tolerance_atr * atr[-1]"),
    ("equal levels pair with the oldest swing in range", STR,
     "for earlier in reversed(earlier_swings):", "for earlier in earlier_swings:"),
    # ---------------------------------------------------------------- premium, discount and pattern
    ("premium and discount are swapped", STR,
     '"zone": "premium" if close > mid else "discount" if close < mid else "equilibrium"}',
     '"zone": "discount" if close > mid else "premium" if close < mid else "equilibrium"}'),
    ("the range position is measured from the top", STR,
     '"position": (close - low) / (high - low),', '"position": (high - close) / (high - low),'),
    ("the equilibrium is not the midpoint", STR,
     "mid, close = (high + low) / 2, bars[t].close", "mid, close = (2 * high + low) / 3, bars[t].close"),
    ("a dealing range may be upside down", STR,
     "if last_high is not None and last_low is not None and last_high.price > last_low.price:",
     "if last_high is not None and last_low is not None:"),
    ("a flat dealing range is accepted", STR,
     "last_low is not None and last_high.price > last_low.price:", "last_low is not None and last_high.price >= last_low.price:"),
    ("equal highs are called higher highs", STR,
     '("HH" if h2 > h1 else "LH" if h2 < h1 else "EH")', '("HH" if h2 >= h1 else "LH" if h2 < h1 else "EH")'),
    ("equal lows are called higher lows", STR,
     '("HL" if l2 > l1 else "LL" if l2 < l1 else "EL"))', '("HL" if l2 >= l1 else "LL" if l2 < l1 else "EL"))'),
    ("the pattern compares the oldest highs", STR,
     "h1, h2 = confirmed_highs[-2].price, confirmed_highs[-1].price", "h1, h2 = confirmed_highs[0].price, confirmed_highs[-1].price"),
    ("the pattern compares the oldest lows", STR,
     "l1, l2 = confirmed_lows[-2].price, confirmed_lows[-1].price", "l1, l2 = confirmed_lows[0].price, confirmed_lows[-1].price"),
    ("the structure state labels are swapped", STR,
     'STATE_OF_PATTERN = {"HH+HL": "bullish", "LH+LL": "bearish"}', 'STATE_OF_PATTERN = {"HH+HL": "bearish", "LH+LL": "bullish"}'),
    ("a mixed pattern counts as a trend", STR,
     'None if pattern is None else STATE_OF_PATTERN.get(pattern, "consolidation")',
     'None if pattern is None else STATE_OF_PATTERN.get(pattern, "bullish")'),
    # ---------------------------------------------------------------- what a snapshot may know
    ("a swing high is reported before it is confirmed", STR,
     'highs = [s for s in res.swings if s.kind == "high" and s.confirmed_at <= t]',
     'highs = [s for s in res.swings if s.kind == "high" and s.index <= t]'),
    ("a swing low is reported before it is confirmed", STR,
     'lows = [s for s in res.swings if s.kind == "low" and s.confirmed_at <= t]',
     'lows = [s for s in res.swings if s.kind == "low" and s.index <= t]'),
    ("a snapshot lists breaks from the future", STR, "breaks = [b for b in res.breaks if b.index <= t]", "breaks = list(res.breaks)"),
    ("a snapshot hides a gap that is filled later", STR,
     "gaps = [g for g in res.gaps if g.formed_at <= t and not (g.filled_at is not None and g.filled_at <= t)]",
     "gaps = [g for g in res.gaps if g.formed_at <= t and g.filled_at is None]"),
    ("a snapshot hides a block that is broken later", STR,
     "blocks = [o for o in res.order_blocks if o.formed_at <= t and not (o.broken_at is not None and o.broken_at <= t)]",
     "blocks = [o for o in res.order_blocks if o.formed_at <= t and o.broken_at is None]"),
    ("a snapshot hides an equal level that is consumed later", STR,
     "equals = [e for e in res.equal_levels if e.formed_at <= t and not (e.consumed_at is not None and e.consumed_at <= t)]",
     "equals = [e for e in res.equal_levels if e.formed_at <= t and e.consumed_at is None]"),
    ("a snapshot shows a gap touched in the future as touched", STR,
     '"touched": g.touched_at is not None and g.touched_at <= t}', '"touched": g.touched_at is not None}'),
    ("a snapshot shows a block touched in the future as touched", STR,
     '"trigger": o.trigger, "touched": o.touched_at is not None and o.touched_at <= t}',
     '"trigger": o.trigger, "touched": o.touched_at is not None}'),
    ("a snapshot lists sweeps from the future", STR, SWEEP_WINDOW, "sweeps = [s for s in res.sweeps if floor < s.index]"),
    ("recent sweeps reach back without limit", STR, SWEEP_WINDOW, "sweeps = [s for s in res.sweeps if s.index <= t]"),
    ("recent breaks reach back without limit", STR,
     'for b in breaks if b.index > floor][-cfg.listed:],', "for b in breaks][-cfg.listed:],"),
    ("snapshot lists are not capped", STR, "for b in breaks if b.index > floor][-cfg.listed:],", "for b in breaks if b.index > floor],"),
    ("the snapshot lists the oldest gaps, not the newest", STR, "for g in gaps][-cfg.listed:],", "for g in gaps][:cfg.listed],"),
    # ---------------------------------------------------------------- volatility regime and breakouts
    ("the volatility ratio leaves out the current ATR", REG,
     "window = atr[i - mean_window + 1:i + 1]", "window = atr[i - mean_window:i]"),
    ("the volatility ratio is upside down", REG, "ratio[i] = atr[i] / mean", "ratio[i] = mean / atr[i]"),
    ("a flat ATR average still gives a ratio", REG, "if mean > 0:", "if True:"),
    ("expansion at exactly the threshold is normal", REG, '"expansion" if r >= cfg.vol_expansion', '"expansion" if r > cfg.vol_expansion'),
    ("contraction at exactly the threshold is normal", REG,
     '"contraction" if r <= cfg.vol_contraction', '"contraction" if r < cfg.vol_contraction'),
    ("expansion and contraction are swapped", REG,
     '"expansion" if r >= cfg.vol_expansion\n                  else "contraction" if r <= cfg.vol_contraction else "normal"',
     '"contraction" if r >= cfg.vol_expansion\n                  else "expansion" if r <= cfg.vol_contraction else "normal"'),
    ("a breakout is a wick beyond the range", REG, "if bars[t].close > highest:", "if bars[t].high > highest:"),
    ("a breakdown is a wick beyond the range", REG, "elif bars[t].close < lowest:", "elif bars[t].low < lowest:"),
    ("the breakout range includes the breaking bar", REG, BREAKOUT_RANGE, "prior = bars[t - w:t + 1]"),
    ("the breakout range is one bar short", REG, BREAKOUT_RANGE, "prior = bars[t - w + 1:t]"),
    ("every bar of a run is a new breakout", REG, "if flags[t] and not flags[t - 1]:", "if flags[t]:"),
    ("a breakout may fail one bar later than allowed", REG, FAIL_RANGE, "min(t + cfg.breakout_fail_bars + 1, n - 1) + 1"),
    ("a breakout may fail one bar sooner than allowed", REG, FAIL_RANGE, "min(t + cfg.breakout_fail_bars - 1, n - 1) + 1"),
    ("a close exactly at the level is not a failed breakout", REG, BREAK_BACK,
     'back = bars[f].close < level if direction == "up" else bars[f].close > level'),
    ("a failed breakout is stamped at the breakout bar", REG,
     "failed.append(FailedBreakout(direction, t, f, level))", "failed.append(FailedBreakout(direction, t, t, level))"),
    ("a breakout can fail more than once", REG,
     "failed.append(FailedBreakout(direction, t, f, level))\n                        break",
     "failed.append(FailedBreakout(direction, t, f, level))"),
    ("a snapshot lists breakouts from the future", REG,
     "recent = [b for b in res.breakouts if floor < b.index <= t]", "recent = [b for b in res.breakouts if floor < b.index]"),
    ("a snapshot lists failures from the future", REG,
     "lost = [f for f in res.failed if floor < f.index <= t]", "lost = [f for f in res.failed if floor < f.breakout_index <= t]"),
    ("recent breakouts reach back without limit", REG,
     "recent = [b for b in res.breakouts if floor < b.index <= t]", "recent = [b for b in res.breakouts if b.index <= t]"),
    ("the snapshot shows the first breakout, not the latest", REG, "last = recent[-1] if recent else None", "last = recent[0] if recent else None"),
    ("the snapshot shows the first failure, not the latest", REG, "miss = lost[-1] if lost else None", "miss = lost[0] if lost else None"),
    # ---------------------------------------------------------------- previous day and week levels
    ("an unfinished daily candle counts as complete", LVL, DONE, "done = [b for b in daily if b.time <= as_of]"),
    ("a daily candle exactly at its close is unfinished", LVL, DONE, "done = [b for b in daily if b.time + DAY < as_of]"),
    ("the broker day is the UTC day", LVL, LEVEL_SHIFT, "return 0"),
    ("the broker day moves to the previous midnight", LVL, LEVEL_SHIFT, "return -(open_time % DAY)"),
    ("weeks start on Thursday", LVL, WEEK_ID, "return day_id // 7"),
    ("weeks start on Sunday", LVL, WEEK_ID, "return (day_id + 4) // 7"),
    ("weeks start on Tuesday", LVL, WEEK_ID, "return (day_id + 2) // 7"),
    ("the previous day is not the newest complete candle", LVL, "previous = done[-1]", "previous = done[0]"),
    ("the current day is read in UTC", LVL, "current = (as_of + _shift(previous.time)) // DAY", "current = as_of // DAY"),
    ("the previous week is the current week", LVL, WEEK_BACK, "week = _week_id(current)"),
    ("the previous week is two weeks back", LVL, WEEK_BACK, "week = _week_id(current) - 2"),
    ("the previous week high is a low", LVL,
     "max(b.high for b in members) if members else None", "min(b.high for b in members) if members else None"),
    ("the previous week low is a high", LVL,
     "min(b.low for b in members) if members else None", "max(b.low for b in members) if members else None"),
    ("the week includes earlier weeks", LVL,
     "if _week_id(_day_id(b.time)) == week]", "if _week_id(_day_id(b.time)) <= week]"),
    ("days_back is off by one", LVL,
     "previous.time, current - _day_id(previous.time), len(members),", "previous.time, current - _day_id(previous.time) + 1, len(members),"),
    ("the week candle count is wrong", LVL,
     "previous.time, current - _day_id(previous.time), len(members),", "previous.time, current - _day_id(previous.time), len(members) + 1,"),
    ("the first candle of the week is the last one", LVL,
     "members[0].time if members else None)", "members[-1].time if members else None)"),
    ("the day high and low are swapped", LVL,
     "return PriorLevels(previous.high, previous.low,", "return PriorLevels(previous.low, previous.high,"),
    ("levels are read with no complete candle", LVL, "    if not done:\n        return PriorLevels()", "    if False:\n        return PriorLevels()"),
    ("daily candles are not validated", LVL, "validate_series(daily)", "pass"),
    # ---------------------------------------------------------------- multi-timeframe votes and bias
    ("RSI thresholds are 50 and 50", MTF, "RSI_BULL, RSI_BEAR = 55.0, 45.0", "RSI_BULL, RSI_BEAR = 50.0, 50.0"),
    ("RSI exactly at the bull threshold votes up", MTF, RSI_VOTE,
     'momentum["rsi"] = 1 if ind["rsi"] >= RSI_BULL else -1 if ind["rsi"] < RSI_BEAR else 0'),
    ("RSI exactly at the bear threshold votes down", MTF, RSI_VOTE,
     'momentum["rsi"] = 1 if ind["rsi"] > RSI_BULL else -1 if ind["rsi"] <= RSI_BEAR else 0'),
    ("RSI votes the wrong way", MTF, RSI_VOTE,
     'momentum["rsi"] = -1 if ind["rsi"] > RSI_BULL else 1 if ind["rsi"] < RSI_BEAR else 0'),
    ("members that disagree still vote", MTF, "return next(iter(values)) if len(values) == 1 else 0", "return max(values)"),
    ("the EMA stack ignores the 50", MTF, EMA_STACK, 'trend["ema_stack"] = 1 if close > e20 else -1 if close < e20 else 0'),
    ("the EMA stack ignores the 20", MTF, EMA_STACK, 'trend["ema_stack"] = 1 if close > e50 else -1 if close < e50 else 0'),
    ("the MACD vote has the wrong sign", MTF,
     'trend["macd"] = 1 if hist > 0 else -1 if hist < 0 else 0', 'trend["macd"] = -1 if hist > 0 else 1 if hist < 0 else 0'),
    ("the stochastic vote has the wrong sign", MTF,
     'momentum["stochastic"] = 1 if k > d else -1 if k < d else 0', 'momentum["stochastic"] = -1 if k > d else 1 if k < d else 0'),
    ("the swing pattern vote has the wrong sign", MTF,
     'structure["swing_pattern"] = {"bullish": 1, "bearish": -1}.get(st["state"], 0)',
     'structure["swing_pattern"] = {"bullish": -1, "bearish": 1}.get(st["state"], 0)'),
    ("consolidation votes like a trend", MTF,
     '{"bullish": 1, "bearish": -1}.get(st["state"], 0)', '{"bullish": 1, "bearish": -1}.get(st["state"], 1)'),
    ("the last-break vote has the wrong sign", MTF,
     'structure["last_break"] = 1 if st["trend"] == "bullish" else -1', 'structure["last_break"] = -1 if st["trend"] == "bullish" else 1'),
    ("min_families is ignored", MTF, "if len(votes) < cfg.min_families:", "if len(votes) < 1:"),
    ("an undecided family is left out of the average", MTF,
     'votes = [f["vote"] for f in families.values() if f["vote"] is not None]',
     'votes = [f["vote"] for f in families.values() if f["vote"]]'),
    ("the bias score is divided by three", MTF, "score = sum(votes) / len(votes)", "score = sum(votes) / 3"),
    ("a score exactly at the threshold is neutral (bullish)", MTF,
     'return ("bullish" if score >= cfg.bias_threshold else', 'return ("bullish" if score > cfg.bias_threshold else'),
    ("a score exactly at the threshold is neutral (bearish)", MTF,
     '"bearish" if score <= -cfg.bias_threshold else "neutral"), score', '"bearish" if score < -cfg.bias_threshold else "neutral"), score'),
    ("the overall view needs more than the threshold (bullish)", MTF,
     'label = "bullish" if score >= cfg.bias_threshold else', 'label = "bullish" if score > cfg.bias_threshold else'),
    ("the overall view needs more than the threshold (bearish)", MTF,
     '"bearish" if score <= -cfg.bias_threshold else "neutral"\n        agreement', '"bearish" if score < -cfg.bias_threshold else "neutral"\n        agreement'),
    ("the ADX trending flag is inverted", MTF,
     '"trending": None if adx is None else adx >= ADX_TRENDING}', '"trending": None if adx is None else adx < ADX_TRENDING}'),
    ("the ADX trending threshold is 15", MTF, "ADX_TRENDING = 25.0", "ADX_TRENDING = 15.0"),
    # ---------------------------------------------------------------- multi-timeframe combination
    ("the overall score is not weighted", MTF,
     'score = sum(cfg.weights[tf] * per[tf]["score"] for tf in usable) / total',
     'score = sum(per[tf]["score"] for tf in usable) / len(usable)'),
    ("the overall score is not divided by the weight present", MTF,
     'score = sum(cfg.weights[tf] * per[tf]["score"] for tf in usable) / total',
     'score = sum(cfg.weights[tf] * per[tf]["score"] for tf in usable) / sum(cfg.weights.values())'),
    ("timeframes with no data count in the overall view", MTF,
     'usable = [tf for tf in names if per[tf]["status"] == "ok"]', "usable = [tf for tf in names]"),
    ("agreement is counted by timeframe, not by weight", MTF,
     'agreement = (sum(cfg.weights[tf] for tf in usable if per[tf]["bias"] == label) / total',
     'agreement = (sum(1 for tf in usable if per[tf]["bias"] == label) / len(usable)'),
    ("conflicts list agreeing timeframes", MTF, 'if per[a]["bias"] != per[b]["bias"]]', 'if per[a]["bias"] == per[b]["bias"]]'),
    ("conflicts name the lower timeframe as higher", MTF,
     '{"higher": a, "lower": b, "higher_bias": per[a]["bias"], "lower_bias": per[b]["bias"]}',
     '{"higher": b, "lower": a, "higher_bias": per[a]["bias"], "lower_bias": per[b]["bias"]}'),
    ("one directional timeframe counts as aligned", MTF,
     '"aligned": len(directional) >= 2 and not conflicts', '"aligned": len(directional) >= 1 and not conflicts'),
    ("aligned ignores conflicts", MTF, '"aligned": len(directional) >= 2 and not conflicts', '"aligned": len(directional) >= 2'),
    ("neutral timeframes can conflict", MTF,
     'directional = [tf for tf in usable if per[tf]["bias"] in ("bullish", "bearish")]', "directional = [tf for tf in usable]"),
    ("timeframes are ordered shortest first", MTF,
     'ORDER = ("D1", "H4", "H1", "M30", "M15", "M5", "M1")', 'ORDER = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")'),
    ("the report time is the oldest close", MTF, "as_of = max(closes) if closes else None", "as_of = min(closes) if closes else None"),
    ("the weights are not echoed", MTF, '"parameters": {"weights": dict(mtf.weights),', '"parameters": {"weights": dict(DEFAULT_WEIGHTS),'),
    ("the weight of a timeframe is not applied", MTF,
     "per = {tf: _timeframe(tf, float(mtf.weights[tf]), analyses.get(tf), mtf) for tf in names}",
     "per = {tf: _timeframe(tf, 1.0, analyses.get(tf), mtf) for tf in names}"),
    ("timeframes without candles are not warned about", MTF,
     '"warnings": ["%s: no candles stored" % tf for tf in names if per[tf]["bars_used"] == 0],', '"warnings": [],'),
    ("the previous day and week levels are not computed", MTF, 'if as_of is not None and frames.get("D1"):', "if False:"),
    # ---------------------------------------------------------------- multi-timeframe setup
    ("the setup looks back one bar too far", MTF, SETUP_WINDOW, "if t - cfg.setup_lookback_bars <= s.index <= t]"),
    ("the setup looks back one bar too few", MTF, SETUP_WINDOW, "if t - cfg.setup_lookback_bars + 1 < s.index <= t]"),
    ("the setup uses the oldest sweep", MTF, "sweep = sweeps[-1]", "sweep = sweeps[0]"),
    ("a low sweep is a bearish setup", MTF,
     'direction = "bullish" if sweep.side == "low" else "bearish"', 'direction = "bearish" if sweep.side == "low" else "bullish"'),
    ("the confirmation may come from the wrong direction", MTF,
     'want = "up" if direction == "bullish" else "down"', 'want = "down" if direction == "bullish" else "up"'),
    ("a confirmation may open during the sweep candle", MTF,
     "closed_at = a.bars[sweep.index].time + STEP_SECONDS[cfg.setup_timeframe]", "closed_at = a.bars[sweep.index].time"),
    ("a confirmation opening exactly at the sweep close is refused", MTF, CONFIRM_OPEN, "c.bars[b.index].time > closed_at:"),
    ("a confirmation only has to close after the sweep", MTF, CONFIRM_OPEN,
     "c.bars[b.index].time + STEP_SECONDS[cfg.confirm_timeframe] > closed_at:"),
    ("any break confirms the setup", MTF,
     "if b.direction == want and c.bars[b.index].time >= closed_at:", "if c.bars[b.index].time >= closed_at:"),
    ("the assessment calls a setup against the bias a setup with it", MTF,
     '    if bias == direction:\n        return {"code": "setup_with_bias_" + suffix,',
     '    if bias != direction:\n        return {"code": "setup_with_bias_" + suffix,'),
    ("the assessment ignores the confirmation", MTF, 'suffix = "confirmed" if confirmed else "awaiting"', 'suffix = "confirmed"'),
    # ---------------------------------------------------------------- multi-timeframe settings
    ("duplicate timeframe weights are accepted", MTF,
     '        if name in weights:\n            raise AnalysisError("timeframe %s is given twice" % name)',
     '        if False:\n            raise AnalysisError("timeframe %s is given twice" % name)'),
    ("a zero weight is accepted", MTF, WEIGHT_OK, "or not math.isfinite(weight) or weight < 0:"),
    ("an infinite weight is accepted", MTF, WEIGHT_OK, "or weight <= 0:"),
    ("a boolean weight is accepted", MTF,
     "if isinstance(weight, bool) or not isinstance(weight, (int, float))", "if not isinstance(weight, (int, float))"),
    ("an unknown weight timeframe is accepted", MTF,
     '            if name not in STEP_SECONDS:\n                raise AnalysisError("unknown timeframe %r" % (name,))\n            if isinstance(weight, bool)',
     "            if isinstance(weight, bool)"),
    ("the confirmation timeframe may equal the setup timeframe", MTF, CONFIRM_ORDER,
     "if STEP_SECONDS[self.confirm_timeframe] > STEP_SECONDS[self.setup_timeframe]:"),
    ("the confirmation timeframe may be longer than the setup", MTF, CONFIRM_ORDER, "if False:"),
    ("zero min_families is accepted", MTF, "self.min_families not in (1, 2, 3)", "self.min_families not in (0, 1, 2, 3)"),
    ("a bias threshold above 1 is accepted", MTF, THRESHOLD_RANGE, "0 < self.bias_threshold <= 2"),
    ("a zero bias threshold is accepted", MTF, THRESHOLD_RANGE, "0 <= self.bias_threshold <= 1"),
    # ---------------------------------------------------------------- the read-only API and the setting
    ("invalid stored candles still answer 200", API, "status_code=503, content={", "status_code=200, content={"),
    ("the multi-timeframe report is served at another path", API, '@router.get("/mtf")', '@router.get("/multi")'),
    ("an offset warning is shown with nothing assumed", API, "    if not assumed:\n        return []", "    if False:\n        return []"),
    ("assumed offsets are not warned about", API,
     '    return ["%s: %d of %d candles use an assumed server-time offset, so their times may be shifted"\n            % (timeframe, assumed, total)]',
     "    return []"),
    ("the single report drops the offset warning", API,
     '"warnings": _offset_warning(timeframe, stored["assumed_offset_bars"], stored["count"]),', '"warnings": [],'),
    ("the multi-timeframe report drops the offset warning", API,
     'report["warnings"] = report["warnings"] + warnings', 'report["warnings"] = report["warnings"]'),
    ("an empty store is analysed anyway", API,
     'if not stored["bars"]:\n        return {**head, "status": "insufficient_data", "warnings": [NO_CANDLES], "analysis": None}',
     'if False:\n        return {**head, "status": "insufficient_data", "warnings": [NO_CANDLES], "analysis": None}'),
    ("an empty store is reported as ok", API,
     'return {**head, "status": "insufficient_data", "warnings": [NO_CANDLES], "analysis": None}',
     'return {**head, "status": "ok", "warnings": [NO_CANDLES], "analysis": None}'),
    ("the multi-timeframe limit may be zero", API, LIMIT_MULTI, LIMIT_MULTI.replace("ge=1", "ge=0")),
    ("the single report limit has no sensible upper bound", API,
     "def one_timeframe(timeframe: Timeframe, limit: int = Query(default=500, ge=1, le=5000),",
     "def one_timeframe(timeframe: Timeframe, limit: int = Query(default=500, ge=1, le=500000),"),
    ("the answer hides the analysis parameters", API,
     'return {"symbol": core.settings.symbol, "data": data, "analysis_parameters": asdict(cfg), **report}',
     'return {"symbol": core.settings.symbol, "data": data, **report}'),
    ("the multi-timeframe report ignores the configured weights", API,
     "mtf = MtfConfig(weights=core.settings.mtf_weight_map())", "mtf = MtfConfig()"),
    ("the multi-timeframe report ignores the limit", API,
     'stored = core.market.read_candles(tf, limit)', 'stored = core.market.read_candles(tf, 500)'),
    ("the single report ignores the timeframe length", API,
     "result = analyze(bars, AnalysisConfig(), STEP_SECONDS[timeframe])", "result = analyze(bars, AnalysisConfig(), None)"),
    ("invalid candles in the multi-timeframe report are not refused", API, "return _invalid(tf, exc)", "raise"),
    ("invalid candles in the single report are not refused", API,
     "return _invalid(timeframe, exc)\n    result = analyze(", "raise\n    result = analyze("),
    # ---------------------------------------------------------------- the chart overlay
    ("overlay: an empty store is analysed anyway", API,
     'if not stored["bars"]:\n        return {**head, "status": "insufficient_data", "warnings": [NO_CANDLES], "overlay": None}',
     'if False:\n        return {**head, "status": "insufficient_data", "warnings": [NO_CANDLES], "overlay": None}'),
    ("overlay: invalid chart candles are not refused", API,
     "return _invalid(timeframe, exc)\n    step = STEP_SECONDS[timeframe]", "raise\n    step = STEP_SECONDS[timeframe]"),
    ("overlay: invalid daily candles are not refused", API, 'return _invalid("D1", exc)', "raise"),
    ("overlay: the levels are read as of the first candle", API,
     "prior_levels(days, bars[-1].time + step)", "prior_levels(days, bars[0].time + step)"),
    ("overlay: too few daily candles are read", API, "max(limit, DAILY_AT_LEAST)", "limit"),
    ("overlay: missing daily candles are not mentioned", API, "        warnings.append(NO_DAILY)", "        pass"),
    ("overlay: the daily offset warning is dropped", API,
     'warnings += _offset_warning("D1", daily["assumed_offset_bars"], daily["count"])', "pass"),
    ("overlay: the chart offset warning is dropped", API,
     'warnings = _offset_warning(timeframe, stored["assumed_offset_bars"], stored["count"])', "warnings = []"),
    ("overlay: the limit may be zero", API,
     "def overlay(timeframe: Timeframe, limit: int = Query(default=500, ge=1, le=5000)",
     "def overlay(timeframe: Timeframe, limit: int = Query(default=500, ge=0, le=5000)"),
    ("overlay: the levels are left out", API, 'drawn["levels"] = prior_levels(', 'drawn["levels_unused"] = prior_levels('),
    ("overlay: the lines are shifted by one bar", ENG,
     '"ema": {str(p): list(series) for p, series in self.ema.items()},',
     '"ema": {str(p): [None] + list(series)[:-1] for p, series in self.ema.items()},'),
    ("overlay: the times are not the candle times", ENG, '"times": times,', '"times": times[1:] + [times[-1]],'),
    ("overlay: a swing sits on the bar that confirmed it", ENG,
     '"swings": [{"kind": s.kind, "time": times[s.index],', '"swings": [{"kind": s.kind, "time": times[s.confirmed_at],'),
    ("overlay: a swing is confirmed when it forms", ENG,
     '"confirmed_time": times[s.confirmed_at]}', '"confirmed_time": times[s.index]}'),
    ("overlay: a break carries the closing price as its level", ENG,
     '"level": b.level,\n                        "swing_time"', '"level": self.bars[b.index].close,\n                        "swing_time"'),
    ("overlay: a break points at the wrong swing", ENG, '"swing_time": times[b.swing_index]', '"swing_time": times[b.index]'),
    ("overlay: the sweeps are left out", ENG,
     '"sweeps": [{"side": s.side, "time": times[s.index], "level": s.level, "of_equal_level": s.of_equal_level}\n                       for s in res.sweeps],',
     '"sweeps": [],'),
    ("overlay: a sweep sits one bar late", ENG,
     '"sweeps": [{"side": s.side, "time": times[s.index],', '"sweeps": [{"side": s.side, "time": times[min(s.index + 1, n - 1)],'),
    ("overlay: the equilibrium is the top of the range", ENG, '"equilibrium": dealing["equilibrium"]', '"equilibrium": dealing["high"]'),
    ("overlay: the equal levels are left out", ENG,
     '"equal_levels": [{"side": e["side"], "level": e["level"]} for e in known["equal_levels"]],', '"equal_levels": [],'),
    ("a bad GT_MTF_WEIGHTS is not caught at start-up", CFG,
     "        if self.mtf_weights.strip():\n            self.mtf_weight_map()", "        if False:\n            self.mtf_weight_map()"),
    ("GT_MTF_WEIGHTS is ignored", CFG, 'mtf_weights=(env.get("GT_MTF_WEIGHTS") or "").strip(),', 'mtf_weights="",'),
    ("empty weights give no default", CFG, "            return dict(DEFAULT_WEIGHTS)", "            return {}"),
    ("a weights error is not turned into a config error", CFG,
     'raise ConfigError("GT_MTF_WEIGHTS: %s" % exc) from None', "raise"),
]

# files added to the analysis package that must be refused by the architecture tests
INTRUDERS = [
    ("analysis reads the clock", "import time\n"),
    ("analysis uses random numbers", "import random\n"),
    ("analysis opens a file", 'data = open("candles.csv").read()\n'),
    ("analysis imports the database layer", "from ..db import session\n"),
    ("analysis imports the safety kernel", "from ..safety import kernel\n"),
    ("analysis imports the risk engine", "from ..risk import engine\n"),
    ("analysis mentions order submission", "# calls place_order here\n"),
]


def fresh():
    if SCR.exists():
        shutil.rmtree(SCR)
    (SCR / "terminal").mkdir(parents=True)
    shutil.copytree(REPO / "terminal" / "backend", SCR / "terminal" / "backend",
                    ignore=shutil.ignore_patterns("__pycache__", "*.db*", ".pytest_cache"))
    for d in REPO.glob("trader-*"):      # the legacy scripts the RSI and ATR oracle tests compare against
        (SCR / d.name).mkdir()
        for f in d.glob("*.py"):
            shutil.copy(f, SCR / d.name / f.name)


def run_suite():
    try:
        p = subprocess.run([sys.executable, "-B", "-m", "pytest", "-x", "-q", "--tb=no", "-p", "no:cacheprovider"] + TESTS,
                           cwd=SCR / "terminal" / "backend", capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:  # a hang is a failure too, but it means a test should fail fast instead
        return 1, "TIMED OUT: a test hung with this breakage; make it fail fast"
    return p.returncode, (p.stdout.strip().splitlines() or [""])[-1]


def main(argv):
    dry = "--dry" in argv
    words = [a for a in argv if not a.startswith("--")]  # keywords, not flags
    chosen = [m for m in MUTATIONS if not words or any(w in m[0] for w in words)]
    extras = [i for i in INTRUDERS if not words or any(w in i[0] for w in words)]
    shard = next((a for a in argv if a.startswith("--shard=")), None)
    if shard:  # --shard=I/N runs every Nth mutation, so several shards can run side by side
        index, count = (int(part) for part in shard.split("=", 1)[1].split("/"))
        chosen = chosen[index::count]
        extras = extras[index::count]
    survivors, total = [], 0
    for name, rel, old, new in chosen:
        total += 1
        fresh()
        path = SCR / "terminal" / "backend" / rel
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            print("BAD MUTATION (matches %d times): %s" % (text.count(old), name))
            survivors.append(name + " [bad mutation]")
            continue
        if dry:
            print("matches   %s" % name)
            continue
        path.write_text(text.replace(old, new), encoding="utf-8")
        code, tail = run_suite()
        caught = code != 0
        print("%-9s %s   (%s)" % ("caught" if caught else "SURVIVED", name, tail), flush=True)
        if not caught:
            survivors.append(name)
    if not dry:
        for name, source in extras:
            total += 1
            fresh()
            (SCR / "terminal" / "backend" / "goldterm" / "analysis" / "intruder.py").write_text(source, encoding="utf-8")
            code, tail = run_suite()
            print("%-9s %s   (%s)" % ("caught" if code != 0 else "SURVIVED", name, tail), flush=True)
            if code == 0:
                survivors.append(name)
    if SCR.exists():
        shutil.rmtree(SCR)
    print("\n%d mutations, %d survived: %s" % (total, len(survivors), survivors or "none"))
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
