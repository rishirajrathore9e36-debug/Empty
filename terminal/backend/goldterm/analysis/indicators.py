"""Indicators. Every function returns a list the same length as its input. The first values, before
there is enough data, are None. Nothing is filled in, and nothing here reads past the bar it
reports on (the value at index i uses only inputs 0..i). Formulas: terminal/docs/indicators.md."""
from __future__ import annotations

import math
from typing import List, NamedTuple, Optional, Sequence

from .bars import AnalysisError, Bar

Series = List[Optional[float]]


def _period(n: object, name: str = "period") -> None:
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise AnalysisError("%s must be a whole number of at least 1: %r" % (name, n))


def _first_defined(values: Sequence[Optional[float]]) -> Optional[int]:
    for i, v in enumerate(values):
        if v is not None:
            if any(x is None for x in values[i:]):
                raise AnalysisError("series has a gap after its first value")
            return i
    return None


def sma(values: Sequence[Optional[float]], n: int) -> Series:
    """Mean of the last n values. None where fewer than n values exist or any value in the window is None."""
    _period(n)
    out: Series = [None] * len(values)
    for i in range(n - 1, len(values)):
        window = values[i - n + 1:i + 1]
        if None not in window:
            out[i] = sum(window) / n
    return out


def ema(values: Sequence[Optional[float]], n: int) -> Series:
    """Exponential average with alpha = 2 / (n + 1), seeded with the plain mean of the first n values
    (the TA-Lib convention). Leading Nones are allowed: the seed starts at the first real value."""
    _period(n)
    out: Series = [None] * len(values)
    start = _first_defined(values)
    if start is None or len(values) - start < n:
        return out
    seed_at = start + n - 1
    prev = sum(values[start:seed_at + 1]) / n
    out[seed_at] = prev
    alpha = 2.0 / (n + 1)
    for i in range(seed_at + 1, len(values)):
        prev = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def _rsi_value(avg_gain: float, avg_loss: float) -> Optional[float]:
    if avg_loss == 0:
        return None if avg_gain == 0 else 100.0     # no movement at all is undefined, not 100
    return 100 - 100 / (1 + avg_gain / avg_loss)


def rsi(closes: Sequence[float], n: int = 14) -> Series:
    """Wilder's RSI. Averages start as the plain mean of the first n changes, then
    avg = (avg * (n - 1) + new) / n. Agrees with the legacy scanner except on a window with no
    movement at all, where the legacy tool returns 100 and this returns None."""
    _period(n)
    out: Series = [None] * len(closes)
    if len(closes) < n + 1:
        return out
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    avg_gain, avg_loss = sum(gains[:n]) / n, sum(losses[:n]) / n
    out[n] = _rsi_value(avg_gain, avg_loss)
    for j in range(n, len(gains)):
        avg_gain = (avg_gain * (n - 1) + gains[j]) / n
        avg_loss = (avg_loss * (n - 1) + losses[j]) / n
        out[j + 1] = _rsi_value(avg_gain, avg_loss)
    return out


class Macd(NamedTuple):
    macd: Series
    signal: Series
    histogram: Series


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> Macd:
    """MACD line = EMA(fast) - EMA(slow). Signal = EMA(signal) of the MACD line. Histogram = line - signal."""
    if fast >= slow:
        raise AnalysisError("macd fast period must be shorter than the slow period")
    fast_ema, slow_ema = ema(closes, fast), ema(closes, slow)
    line = [None if a is None or b is None else a - b for a, b in zip(fast_ema, slow_ema)]
    sig = ema(line, signal)
    hist = [None if m is None or s is None else m - s for m, s in zip(line, sig)]
    return Macd(line, sig, hist)


def true_range(bars: Sequence[Bar]) -> List[float]:
    """max(high - low, |high - previous close|, |low - previous close|). The first bar has no
    previous close and uses high - low (the same convention as the legacy exit tool)."""
    out: List[float] = []
    prev: Optional[float] = None
    for b in bars:
        tr = b.high - b.low
        if prev is not None:
            tr = max(tr, abs(b.high - prev), abs(b.low - prev))
        out.append(tr)
        prev = b.close
    return out


def atr(bars: Sequence[Bar], n: int = 14) -> Series:
    """Wilder's ATR: the first value is the mean of the first n true ranges, then
    atr = (atr * (n - 1) + tr) / n."""
    _period(n)
    out: Series = [None] * len(bars)
    if len(bars) < n:
        return out
    tr = true_range(bars)
    value = sum(tr[:n]) / n
    out[n - 1] = value
    for i in range(n, len(bars)):
        value = (value * (n - 1) + tr[i]) / n
        out[i] = value
    return out


def atr_sma(bars: Sequence[Bar], n: int = 14) -> Series:
    """Simple mean of the last n true ranges. This is what the legacy exit tool calls ATR. It is NOT
    Wilder's ATR, so the two must never be mixed in one comparison."""
    _period(n)
    return sma(true_range(bars), n)


class Bollinger(NamedTuple):
    middle: Series
    upper: Series
    lower: Series
    percent_b: Series
    bandwidth: Series


def bollinger(closes: Sequence[float], n: int = 20, k: float = 2.0) -> Bollinger:
    """Middle = SMA(n). Bands = middle +/- k * population standard deviation of the same n closes
    (divide by n, not n - 1). %B = (close - lower) / (upper - lower). Bandwidth = (upper - lower) / middle."""
    _period(n)
    size = len(closes)
    middle, upper, lower, pct, width = ([None] * size for _ in range(5))
    for i in range(n - 1, size):
        window = closes[i - n + 1:i + 1]
        mid = sum(window) / n
        sd = math.sqrt(sum((x - mid) ** 2 for x in window) / n)
        middle[i], upper[i], lower[i] = mid, mid + k * sd, mid - k * sd
        if upper[i] != lower[i]:
            pct[i] = (closes[i] - lower[i]) / (upper[i] - lower[i])
        if mid != 0:
            width[i] = (upper[i] - lower[i]) / mid
    return Bollinger(middle, upper, lower, pct, width)


class Stochastic(NamedTuple):
    k: Series
    d: Series


def stochastic(bars: Sequence[Bar], k: int = 14, smooth: int = 3, d: int = 3) -> Stochastic:
    """Raw %K = 100 * (close - lowest low of k bars) / (highest high - lowest low). It is None when the
    window is perfectly flat. %K (slow) = SMA(smooth) of raw %K. %D = SMA(d) of %K."""
    _period(k)
    raw: Series = [None] * len(bars)
    for i in range(k - 1, len(bars)):
        window = bars[i - k + 1:i + 1]
        high, low = max(b.high for b in window), min(b.low for b in window)
        if high > low:
            raw[i] = 100.0 * (bars[i].close - low) / (high - low)
    slow = sma(raw, smooth)
    return Stochastic(slow, sma(slow, d))


class Adx(NamedTuple):
    plus_di: Series
    minus_di: Series
    adx: Series


def adx(bars: Sequence[Bar], n: int = 14) -> Adx:
    """Wilder's ADX with +DI and -DI. Directional movement: up = high - previous high, down = previous
    low - low; +DM = up when up > down and up > 0, -DM = down when down > up and down > 0. TR and both DMs
    are smoothed as s = s - s / n + new (first value: the sum of bars 1..n). DI = 100 * smoothed DM /
    smoothed TR. DX = 100 * |+DI - -DI| / (+DI + -DI). ADX starts as the mean of DX over bars n..2n-1,
    then adx = (adx * (n - 1) + dx) / n. A window with no movement at all has DI = 0 and DX = 0."""
    _period(n)
    size = len(bars)
    plus_di: Series = [None] * size
    minus_di: Series = [None] * size
    out: Series = [None] * size
    if size < n + 1:
        return Adx(plus_di, minus_di, out)
    tr, pdm, mdm = [0.0] * size, [0.0] * size, [0.0] * size
    for i in range(1, size):
        up = bars[i].high - bars[i - 1].high
        down = bars[i - 1].low - bars[i].low
        pdm[i] = up if (up > down and up > 0) else 0.0
        mdm[i] = down if (down > up and down > 0) else 0.0
        prev_close = bars[i - 1].close
        tr[i] = max(bars[i].high - bars[i].low, abs(bars[i].high - prev_close), abs(bars[i].low - prev_close))
    s_tr, s_p, s_m = sum(tr[1:n + 1]), sum(pdm[1:n + 1]), sum(mdm[1:n + 1])
    dx: Series = [None] * size
    for i in range(n, size):
        if i > n:
            s_tr = s_tr - s_tr / n + tr[i]
            s_p = s_p - s_p / n + pdm[i]
            s_m = s_m - s_m / n + mdm[i]
        p, m = (0.0, 0.0) if s_tr == 0 else (100.0 * s_p / s_tr, 100.0 * s_m / s_tr)
        plus_di[i], minus_di[i] = p, m
        dx[i] = 0.0 if p + m == 0 else 100.0 * abs(p - m) / (p + m)
    first = 2 * n - 1
    if size > first:
        value = sum(dx[n:first + 1]) / n
        out[first] = value
        for i in range(first + 1, size):
            value = (value * (n - 1) + dx[i]) / n
            out[i] = value
    return Adx(plus_di, minus_di, out)


def vwap(bars: Sequence[Bar], anchor_seconds: int = 0) -> Series:
    """Tick-volume weighted average of the typical price (high + low + close) / 3, restarted each day.
    A day is 86400 seconds counted from anchor_seconds after UTC midnight (default 00:00 UTC). The
    volume is the broker's tick volume, not traded volume, so this is only an approximation of VWAP.
    None when a bar of the day so far has no volume, or the day's volume is zero."""
    out: Series = []
    day: Optional[int] = None
    weighted = total = 0.0
    complete = True
    for b in bars:
        this_day = (b.time - anchor_seconds) // 86400
        if this_day != day:
            day, weighted, total, complete = this_day, 0.0, 0.0, True
        if b.volume is None:
            complete = False
        else:
            weighted += (b.high + b.low + b.close) / 3.0 * b.volume
            total += b.volume
        out.append(weighted / total if complete and total > 0 else None)
    return out
