"""Thin wrappers over the legacy functions, used as reference implementations in tests.

They exist so new code can be compared with what the original tools compute. They are not used
to trade. Names say what the legacy math really is (see docs/01 finding F7: the legacy ATR is a
simple mean of true range, not Wilder's).
"""
from __future__ import annotations

from typing import Optional, Sequence

from .loader import load_legacy


def rsi_wilder(closes: Sequence[float], n: int = 14) -> Optional[float]:
    """Wilder RSI exactly as trader-scanner computes it. None when fewer than n + 1 closes."""
    return load_legacy("scanner").rsi([float(c) for c in closes], n)


def atr_sma_true_range(bars: Sequence[dict], n: int = 14):
    """Mean of the last n true ranges as trader-exit computes it. bars need keys h, l, c.
    The first bar uses high minus low. Returns (value, bars_used). NOT Wilder's ATR."""
    return load_legacy("exit").atr_of(list(bars), n)


def session_bars() -> int:
    """Bars per session the Time Machine assumes (78 five-minute bars of a US session)."""
    return int(load_legacy("timemachine").SESSION_BARS)


def legacy_simulate(pool, entry: float, stop: float, target: float, k: int, last: int, *,
                    replays: int = 10000, seed: int = 19, window: int = 2, side: str = "buy") -> dict:
    """The Time Machine's Monte Carlo. A bar that touches both stop and target counts as the stop."""
    return load_legacy("timemachine").simulate(pool, entry, stop, target, k, last, replays=replays,
                                               seed=seed, window=window, side=side)
