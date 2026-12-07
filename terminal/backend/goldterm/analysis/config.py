"""Every number that shapes a result lives here, so a result can be reproduced from the OHLC data
plus these values. The API echoes them with every answer. Defaults are conventions, not claims."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

from .bars import AnalysisError


def _whole(name: str, value: object, minimum: int = 1) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise AnalysisError("%s must be a whole number of at least %d: %r" % (name, minimum, value))


def _number(name: str, value: object, minimum: float, strict: bool = False) -> None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    if not ok or (value <= minimum if strict else value < minimum):
        raise AnalysisError("%s must be a number %s %s: %r" % (name, ">" if strict else ">=", minimum, value))


@dataclass(frozen=True)
class AnalysisConfig:
    ema_periods: Tuple[int, ...] = (9, 20, 50, 100, 200)
    rsi_period: int = 14
    macd: Tuple[int, int, int] = (12, 26, 9)            # fast, slow, signal
    atr_period: int = 14
    bollinger_period: int = 20
    bollinger_k: float = 2.0
    stochastic: Tuple[int, int, int] = (14, 3, 3)       # lookback, smoothing of %K, smoothing for %D
    adx_period: int = 14
    swing_strength: int = 3             # bars on each side that must be lower (higher for lows)
    eq_tolerance_atr: float = 0.1       # equal highs/lows: levels within this many ATRs
    eq_lookback_bars: int = 200         # how far back an earlier swing can pair into an equal level
    fvg_min_atr: float = 0.1            # ignore fair value gaps smaller than this many ATRs (0 = keep all)
    breakout_window: int = 20           # a breakout closes beyond the previous N bars' extreme
    breakout_fail_bars: int = 3         # it fails if a close is back inside within this many bars
    vol_mean_window: int = 50           # ATR is compared with its own average over this many bars
    vol_expansion: float = 1.25
    vol_contraction: float = 0.75
    recent_bars: int = 50               # how far back "recent" events reach in a snapshot
    listed: int = 5                     # at most this many items in each snapshot list

    def __post_init__(self) -> None:
        if not self.ema_periods:
            raise AnalysisError("ema_periods must not be empty")
        for p in self.ema_periods:
            _whole("ema period", p)
        for name in ("rsi_period", "atr_period", "bollinger_period", "adx_period", "swing_strength",
                     "eq_lookback_bars", "breakout_window", "breakout_fail_bars", "vol_mean_window",
                     "recent_bars", "listed"):
            _whole(name, getattr(self, name))
        for name, group in (("macd", self.macd), ("stochastic", self.stochastic)):
            if len(group) != 3:
                raise AnalysisError("%s needs three whole numbers" % name)
            for v in group:
                _whole(name, v)
        if self.macd[0] >= self.macd[1]:
            raise AnalysisError("macd fast period must be shorter than the slow period")
        _number("bollinger_k", self.bollinger_k, 0.0, strict=True)
        _number("eq_tolerance_atr", self.eq_tolerance_atr, 0.0)
        _number("fvg_min_atr", self.fvg_min_atr, 0.0)
        _number("vol_expansion", self.vol_expansion, 1.0, strict=True)
        _number("vol_contraction", self.vol_contraction, 0.0, strict=True)
        if self.vol_contraction >= 1.0:
            raise AnalysisError("vol_contraction must be below 1")
