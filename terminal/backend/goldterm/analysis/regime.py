"""Volatility regime, breakouts and failed breakouts. Mechanical rules on OHLC bars (terminal/docs/indicators.md).
Each failure is stamped with the bar at which it became known, so nothing looks ahead."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from .bars import Bar
from .config import AnalysisConfig


@dataclass(frozen=True)
class Breakout:
    direction: str      # "up" or "down"
    index: int          # the first bar of a run whose close went beyond the previous N bars' extreme
    level: float        # that extreme


@dataclass(frozen=True)
class FailedBreakout:
    direction: str
    breakout_index: int
    index: int          # the bar that closed back inside, within breakout_fail_bars of the breakout
    level: float


@dataclass
class RegimeResult:
    ratio: List[Optional[float]]            # per bar: ATR divided by its own average over vol_mean_window bars
    volatility: List[Optional[str]]         # per bar: "expansion", "contraction" or "normal"
    breakouts: List[Breakout]
    failed: List[FailedBreakout]


def analyze_regime(bars: Sequence[Bar], cfg: AnalysisConfig, atr: Sequence[Optional[float]]) -> RegimeResult:
    n, mean_window = len(bars), cfg.vol_mean_window
    ratio: List[Optional[float]] = [None] * n
    for i in range(mean_window - 1, n):
        window = atr[i - mean_window + 1:i + 1]
        if None not in window:
            mean = sum(window) / mean_window
            if mean > 0:
                ratio[i] = atr[i] / mean
    volatility = [None if r is None else "expansion" if r >= cfg.vol_expansion
                  else "contraction" if r <= cfg.vol_contraction else "normal" for r in ratio]

    w = cfg.breakout_window
    up, down = [False] * n, [False] * n
    level_up: List[Optional[float]] = [None] * n
    level_down: List[Optional[float]] = [None] * n
    for t in range(w, n):
        prior = bars[t - w:t]
        highest, lowest = max(b.high for b in prior), min(b.low for b in prior)
        if bars[t].close > highest:
            up[t], level_up[t] = True, highest
        elif bars[t].close < lowest:
            down[t], level_down[t] = True, lowest
    breakouts: List[Breakout] = []
    failed: List[FailedBreakout] = []
    for t in range(w, n):
        for direction, flags, levels in (("up", up, level_up), ("down", down, level_down)):
            if flags[t] and not flags[t - 1]:
                level = levels[t]
                breakouts.append(Breakout(direction, t, level))
                for f in range(t + 1, min(t + cfg.breakout_fail_bars, n - 1) + 1):
                    back = bars[f].close <= level if direction == "up" else bars[f].close >= level
                    if back:
                        failed.append(FailedBreakout(direction, t, f, level))
                        break
    return RegimeResult(ratio, volatility, breakouts, failed)


def snapshot(res: RegimeResult, bars: Sequence[Bar], t: int, cfg: AnalysisConfig) -> dict:
    floor = t - cfg.recent_bars
    recent = [b for b in res.breakouts if floor < b.index <= t]
    lost = [f for f in res.failed if floor < f.index <= t]
    last = recent[-1] if recent else None
    miss = lost[-1] if lost else None
    return {
        "volatility": res.volatility[t],
        "atr_ratio": res.ratio[t],
        "breakout": None if last is None else {"direction": last.direction, "index": last.index,
                                               "time": bars[last.index].time, "level": last.level,
                                               "bars_ago": t - last.index},
        "failed_breakout": None if miss is None else {"direction": miss.direction, "breakout_index": miss.breakout_index,
                                                      "index": miss.index, "time": bars[miss.index].time,
                                                      "level": miss.level, "bars_ago": t - miss.index},
    }
