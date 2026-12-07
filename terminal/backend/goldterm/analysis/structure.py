"""Swings, structure breaks (BOS, CHoCH), fair value gaps, order blocks, liquidity sweeps, equal highs
and lows, and the dealing range (premium and discount). These are mechanical rules on OHLC bars, one
reasonable convention among several. They say what the prices did, not why. Exact definitions:
terminal/docs/indicators.md.

No look-ahead: a swing is only known `strength` bars after it formed (confirmed_at), and every
event carries the index of the bar at which it became known. Anything whose status can change later
(a gap being filled, a block being broken) carries the index of the bar that changed it, so the state
as of bar t is recoverable (see snapshot) without reading any later bar."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .bars import Bar
from .config import AnalysisConfig


@dataclass(frozen=True)
class Swing:
    kind: str           # "high" or "low"
    index: int          # the bar that is the extreme
    price: float
    confirmed_at: int   # index + strength: the first bar at which it is known


@dataclass(frozen=True)
class Break:
    kind: str           # "BOS" (break with the trend) or "CHoCH" (break against it)
    direction: str      # "up" or "down"
    index: int          # the bar whose close went beyond the level
    level: float
    swing_index: int    # the swing that was broken


@dataclass
class Gap:
    direction: str      # "bullish" or "bearish"
    formed_at: int      # the third candle of the pattern
    top: float
    bottom: float
    touched_at: Optional[int] = None    # first later bar whose range entered the gap
    filled_at: Optional[int] = None     # first later bar whose range crossed the whole gap


@dataclass
class OrderBlock:
    direction: str      # "bullish" (last down candle before an up break) or "bearish"
    formed_at: int      # the bar whose close broke structure; the block is unknown before it
    source_index: int   # the candle that is the block
    top: float
    bottom: float
    open: float
    close: float
    trigger: str        # "BOS" or "CHoCH"
    touched_at: Optional[int] = None    # first later bar whose range entered the block
    broken_at: Optional[int] = None     # first later bar that closed beyond its far side


@dataclass(frozen=True)
class Sweep:
    side: str           # "high": a wick above earlier highs that closed back below. "low": the mirror
    index: int
    level: float        # the highest (for highs) or lowest (for lows) swing level swept by this bar
    swing_index: int
    extent: float       # how far the wick went beyond the level
    count: int          # how many swing levels this bar swept
    of_equal_level: bool


@dataclass
class EqualLevel:
    side: str           # "high" or "low"
    level: float        # the higher of two equal highs, the lower of two equal lows
    first_index: int
    second_index: int
    formed_at: int      # when the later swing was confirmed
    consumed_at: Optional[int] = None   # first later bar that traded beyond the level


@dataclass
class StructureResult:
    swings: List[Swing]
    breaks: List[Break]
    gaps: List[Gap]
    order_blocks: List[OrderBlock]
    sweeps: List[Sweep]
    equal_levels: List[EqualLevel]
    trend: List[Optional[str]]              # per bar: "bullish", "bearish", or None before the first break
    pattern: List[Optional[str]]            # per bar: e.g. "HH+HL", from the last two swing highs and lows
    dealing_high: List[Optional[float]]     # per bar: latest confirmed swing high, when it is above the low
    dealing_low: List[Optional[float]]


def find_swings(bars: Sequence[Bar], k: int) -> List[Swing]:
    """A swing high is a bar whose high is above the highs of the k bars before it and at least the
    highs of the k bars after it (so of equal highs side by side, the first counts). Lows mirror that.
    It is confirmed k bars later, when the bars after it exist."""
    out: List[Swing] = []
    for i in range(k, len(bars) - k):
        high, low = bars[i].high, bars[i].low
        if all(high > bars[j].high for j in range(i - k, i)) and all(high >= bars[j].high for j in range(i + 1, i + k + 1)):
            out.append(Swing("high", i, high, i + k))
        if all(low < bars[j].low for j in range(i - k, i)) and all(low <= bars[j].low for j in range(i + 1, i + k + 1)):
            out.append(Swing("low", i, low, i + k))
    return out


def _order_block(bars: Sequence[Bar], brk: Break) -> Optional[OrderBlock]:
    """For an up break: the last down candle (close below open) at or before the lowest low reached
    between the broken swing and the breaking bar. For a down break: the mirror. None when there is none."""
    s, t = brk.swing_index, brk.index
    if brk.direction == "up":
        m = min(range(s + 1, t + 1), key=lambda j: (bars[j].low, j))
        found = next((j for j in range(m, s, -1) if bars[j].close < bars[j].open), None)
        direction = "bullish"
    else:
        m = max(range(s + 1, t + 1), key=lambda j: (bars[j].high, -j))
        found = next((j for j in range(m, s, -1) if bars[j].close > bars[j].open), None)
        direction = "bearish"
    if found is None:
        return None
    b = bars[found]
    return OrderBlock(direction, t, found, b.high, b.low, b.open, b.close, brk.kind)


def analyze_structure(bars: Sequence[Bar], cfg: AnalysisConfig, atr: Sequence[Optional[float]]) -> StructureResult:
    n = len(bars)
    swings = find_swings(bars, cfg.swing_strength)
    arriving: Dict[int, List[Swing]] = {}
    for s in swings:
        arriving.setdefault(s.confirmed_at, []).append(s)
    res = StructureResult(swings, [], [], [], [], [], [], [], [], [])

    last_high: Optional[Swing] = None
    last_low: Optional[Swing] = None
    high_broken = low_broken = False
    trend: Optional[str] = None
    open_highs: List[Swing] = []        # confirmed swings that no later high/low has traded beyond yet
    open_lows: List[Swing] = []
    confirmed_highs: List[Swing] = []
    confirmed_lows: List[Swing] = []
    eq_members: Dict[Tuple[str, int], int] = {}
    live_gaps: List[Gap] = []
    live_blocks: List[OrderBlock] = []
    live_equals: List[EqualLevel] = []

    for t in range(n):
        bar = bars[t]

        # a. gaps, blocks and equal levels formed on earlier bars meet this bar
        for gap in list(live_gaps):
            if gap.direction == "bullish":
                touched, filled = bar.low <= gap.top, bar.low <= gap.bottom
            else:
                touched, filled = bar.high >= gap.bottom, bar.high >= gap.top
            if touched and gap.touched_at is None:
                gap.touched_at = t
            if filled:
                gap.filled_at = t
                live_gaps.remove(gap)
        for block in list(live_blocks):
            if block.direction == "bullish":
                touched, broken = bar.low <= block.top, bar.close < block.bottom
            else:
                touched, broken = bar.high >= block.bottom, bar.close > block.top
            if touched and block.touched_at is None:
                block.touched_at = t
            if broken:
                block.broken_at = t
                live_blocks.remove(block)
        for eq in list(live_equals):
            if (bar.high > eq.level) if eq.side == "high" else (bar.low < eq.level):
                eq.consumed_at = t
                live_equals.remove(eq)

        # b. a close beyond the latest confirmed swing breaks structure (each swing is broken once)
        if last_high is not None and not high_broken and bar.close > last_high.price:
            brk = Break("CHoCH" if trend == "bearish" else "BOS", "up", t, last_high.price, last_high.index)
            res.breaks.append(brk)
            high_broken, trend = True, "bullish"
            block = _order_block(bars, brk)
            if block is not None:
                res.order_blocks.append(block)
                live_blocks.append(block)
        elif last_low is not None and not low_broken and bar.close < last_low.price:
            brk = Break("CHoCH" if trend == "bullish" else "BOS", "down", t, last_low.price, last_low.index)
            res.breaks.append(brk)
            low_broken, trend = True, "bearish"
            block = _order_block(bars, brk)
            if block is not None:
                res.order_blocks.append(block)
                live_blocks.append(block)

        # c. a wick beyond a confirmed swing that closes back inside it is a sweep. A close beyond it is not.
        for side, pool in (("high", open_highs), ("low", open_lows)):
            swept: List[Swing] = []
            for s in list(pool):
                beyond = bar.high > s.price if side == "high" else bar.low < s.price
                if beyond:
                    pool.remove(s)
                    if (bar.close <= s.price) if side == "high" else (bar.close >= s.price):
                        swept.append(s)
            if swept:
                far = max(swept, key=lambda s: s.price) if side == "high" else min(swept, key=lambda s: s.price)
                extent = bar.high - far.price if side == "high" else far.price - bar.low
                res.sweeps.append(Sweep(side, t, far.price, far.index, extent, len(swept),
                                        any((side, s.index) in eq_members for s in swept)))

        # d. a fair value gap: the first and third candles of three leave a hole the middle one did not cover
        if t >= 2:
            first = bars[t - 2]
            if bar.low > first.high:
                direction, top, bottom = "bullish", bar.low, first.high
            elif bar.high < first.low:
                direction, top, bottom = "bearish", first.low, bar.high
            else:
                direction = None
            if direction is not None:
                size = top - bottom
                if cfg.fvg_min_atr == 0:
                    keep = True
                else:
                    keep = atr[t] is not None and size >= cfg.fvg_min_atr * atr[t]
                if keep:
                    gap = Gap(direction, t, top, bottom)
                    res.gaps.append(gap)
                    live_gaps.append(gap)

        # e. swings that become known on this bar
        for s in arriving.get(t, ()):
            pool = open_highs if s.kind == "high" else open_lows
            earlier_swings = confirmed_highs if s.kind == "high" else confirmed_lows
            tolerance = None if atr[t] is None else cfg.eq_tolerance_atr * atr[t]
            if tolerance is not None:
                # equal levels: an earlier swing of the same kind within the tolerance, with no bar between
                # the two trading beyond the more extreme of them (that would have swept both)
                for earlier in reversed(earlier_swings):
                    if s.index - earlier.index > cfg.eq_lookback_bars:
                        break
                    if abs(earlier.price - s.price) > tolerance:
                        continue
                    between = bars[earlier.index + 1:s.index]
                    if s.kind == "high":
                        level = max(earlier.price, s.price)
                        clear = all(b.high <= level for b in between)
                    else:
                        level = min(earlier.price, s.price)
                        clear = all(b.low >= level for b in between)
                    if clear:
                        eq = EqualLevel(s.kind, level, earlier.index, s.index, t)
                        res.equal_levels.append(eq)
                        live_equals.append(eq)
                        eq_members.setdefault((s.kind, earlier.index), t)
                        eq_members.setdefault((s.kind, s.index), t)
                        break
            pool.append(s)
            if s.kind == "high":
                confirmed_highs.append(s)
                last_high, high_broken = s, False
            else:
                confirmed_lows.append(s)
                last_low, low_broken = s, False

        # f. the state after this bar
        res.trend.append(trend)
        if len(confirmed_highs) >= 2 and len(confirmed_lows) >= 2:
            h1, h2 = confirmed_highs[-2].price, confirmed_highs[-1].price
            l1, l2 = confirmed_lows[-2].price, confirmed_lows[-1].price
            res.pattern.append(("HH" if h2 > h1 else "LH" if h2 < h1 else "EH") + "+" +
                               ("HL" if l2 > l1 else "LL" if l2 < l1 else "EL"))
        else:
            res.pattern.append(None)
        if last_high is not None and last_low is not None and last_high.price > last_low.price:
            res.dealing_high.append(last_high.price)
            res.dealing_low.append(last_low.price)
        else:
            res.dealing_high.append(None)
            res.dealing_low.append(None)
    return res


# ------------------------------------------------------------------ what is known as of bar t
def _swing(s: Swing, bars: Sequence[Bar]) -> dict:
    return {"index": s.index, "time": bars[s.index].time, "price": s.price, "confirmed_at": s.confirmed_at}


def _break(b: Break, bars: Sequence[Bar], t: int) -> dict:
    return {"kind": b.kind, "direction": b.direction, "index": b.index, "time": bars[b.index].time,
            "level": b.level, "swing_index": b.swing_index, "bars_ago": t - b.index}


STATE_OF_PATTERN = {"HH+HL": "bullish", "LH+LL": "bearish"}


def snapshot(res: StructureResult, bars: Sequence[Bar], t: int, cfg: AnalysisConfig) -> dict:
    """The structure as it was known at the close of bar t, using only what had happened by then."""
    floor = t - cfg.recent_bars
    highs = [s for s in res.swings if s.kind == "high" and s.confirmed_at <= t]
    lows = [s for s in res.swings if s.kind == "low" and s.confirmed_at <= t]
    breaks = [b for b in res.breaks if b.index <= t]
    pattern = res.pattern[t]
    dealing = None
    if res.dealing_high[t] is not None:
        high, low = res.dealing_high[t], res.dealing_low[t]
        mid, close = (high + low) / 2, bars[t].close
        dealing = {"high": high, "low": low, "equilibrium": mid, "position": (close - low) / (high - low),
                   "zone": "premium" if close > mid else "discount" if close < mid else "equilibrium"}
    gaps = [g for g in res.gaps if g.formed_at <= t and not (g.filled_at is not None and g.filled_at <= t)]
    blocks = [o for o in res.order_blocks if o.formed_at <= t and not (o.broken_at is not None and o.broken_at <= t)]
    equals = [e for e in res.equal_levels if e.formed_at <= t and not (e.consumed_at is not None and e.consumed_at <= t)]
    sweeps = [s for s in res.sweeps if floor < s.index <= t]
    return {
        "state": None if pattern is None else STATE_OF_PATTERN.get(pattern, "consolidation"),
        "pattern": pattern,
        "trend": res.trend[t],
        "last_swing_high": _swing(highs[-1], bars) if highs else None,
        "last_swing_low": _swing(lows[-1], bars) if lows else None,
        "last_break": _break(breaks[-1], bars, t) if breaks else None,
        "recent_breaks": [_break(b, bars, t) for b in breaks if b.index > floor][-cfg.listed:],
        "dealing_range": dealing,
        "open_fair_value_gaps": [{"direction": g.direction, "formed_at": g.formed_at, "time": bars[g.formed_at].time,
                                  "top": g.top, "bottom": g.bottom, "size": g.top - g.bottom,
                                  "touched": g.touched_at is not None and g.touched_at <= t}
                                 for g in gaps][-cfg.listed:],
        "open_order_blocks": [{"direction": o.direction, "formed_at": o.formed_at, "source_index": o.source_index,
                               "time": bars[o.source_index].time, "top": o.top, "bottom": o.bottom,
                               "trigger": o.trigger, "touched": o.touched_at is not None and o.touched_at <= t}
                              for o in blocks][-cfg.listed:],
        "recent_sweeps": [{"side": s.side, "index": s.index, "time": bars[s.index].time, "level": s.level,
                           "extent": s.extent, "count": s.count, "of_equal_level": s.of_equal_level,
                           "bars_ago": t - s.index} for s in sweeps][-cfg.listed:],
        "equal_levels": [{"side": e.side, "level": e.level, "first_index": e.first_index,
                          "second_index": e.second_index, "formed_at": e.formed_at} for e in equals][-cfg.listed:],
    }
