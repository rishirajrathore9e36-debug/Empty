"""Bars for the analysis tests. Hand-built fixtures say exactly what each bar is; the random walk is only
used to compare with an independent implementation or to check that nothing looks ahead."""
import random

from goldterm.analysis import Bar

T0 = 1_700_006_400            # Wednesday 2023-11-15 00:00:00 UTC; any fixed start would do
STEP = 60

# (open, high, low, close). With a swing strength of 1 this has a swing high at 12 (bar 1), a wick to 12.6 on bar 3
# that closes back below it (a sweep of that high), and a close above the later swing high on bar 5 (a break up).
SWEEP_ROWS = [(9, 10, 8, 9), (9, 12, 9, 11), (11, 11.5, 10, 10.5), (10.5, 12.6, 10.2, 11.8), (11.8, 12.0, 11.0, 11.5),
              (11.5, 12.7, 11.2, 12.65)]


def mirror(bars, k=20.0):
    """The same path turned upside down: every price p becomes k - p (so a high becomes a low)."""
    return [Bar(b.time, k - b.open, k - b.low, k - b.high, k - b.close, b.volume) for b in bars]


def coarse(bars, tick=0.5):
    """The same path with every price snapped to a grid, so that equal prices are everywhere. A grid of 0.5 is
    exact in binary arithmetic, so shifting, scaling by a power of two or turning prices upside down loses nothing."""
    def snap(x): return round(x / tick) * tick
    out = []
    for b in bars:
        o, c = snap(b.open), snap(b.close)
        out.append(Bar(b.time, o, max(snap(b.high), o, c), min(snap(b.low), o, c), c, b.volume))
    return out


def transform(bars, scale=1.0, shift=0.0):
    """Every price p becomes p * scale + shift."""
    return [Bar(b.time, b.open * scale + shift, b.high * scale + shift, b.low * scale + shift, b.close * scale + shift,
                b.volume) for b in bars]


def hlc(rows, step=STEP, t0=T0):
    """Bars from (high, low, close) rows. The open equals the close, which is a legal bar."""
    return [Bar(t0 + i * step, c, h, l, c) for i, (h, l, c) in enumerate(rows)]


def ohlc(rows, step=STEP, t0=T0):
    """Bars from (open, high, low, close) rows."""
    return [Bar(t0 + i * step, o, h, l, c) for i, (o, h, l, c) in enumerate(rows)]


def hl(highs, lows, step=STEP, t0=T0):
    """Bars from separate high and low lists. Open and close sit at the middle of the bar."""
    return [Bar(t0 + i * step, (h + l) / 2, h, l, (h + l) / 2) for i, (h, l) in enumerate(zip(highs, lows))]


def walk(n, seed=1, start=1000.0, step=300, t0=T0, spread=3.0, wick=2.0):
    """A seeded random walk of n legal bars with tick volume."""
    rnd = random.Random(seed)
    price, bars = start, []
    for i in range(n):
        o = price
        c = o + rnd.uniform(-spread, spread)
        h = max(o, c) + rnd.uniform(0, wick)
        l = min(o, c) - rnd.uniform(0, wick)
        bars.append(Bar(t0 + i * step, o, h, l, c, rnd.randint(50, 500)))
        price = c
    return bars


def vol_walk(segments, seed=1, start=1000.0, step=300, t0=T0):
    """A seeded random walk whose volatility changes: `segments` is a list of (bars, spread, wick). Calm and wild
    stretches make the volatility regime move between contraction, normal and expansion."""
    rnd = random.Random(seed)
    price, bars, i = start, [], 0
    for n, spread, wick in segments:
        for _ in range(n):
            o = price
            c = o + rnd.uniform(-spread, spread)
            h = max(o, c) + rnd.uniform(0, wick)
            l = min(o, c) - rnd.uniform(0, wick)
            bars.append(Bar(t0 + i * step, o, h, l, c, rnd.randint(50, 500)))
            price = c
            i += 1
    return bars


CALM_WILD = [(120, 0.5, 0.3), (80, 6.0, 3.0), (120, 0.5, 0.3), (80, 6.0, 3.0), (100, 1.5, 1.0), (100, 0.5, 0.3)]


def garbage(n, start_time, step=300, seed=99):
    """n legal bars with wild prices, to replace the future in a look-ahead test."""
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        mid = rnd.choice([1.0, 1e6, 5e3, 40.0]) * rnd.uniform(0.5, 2.0)
        o, c = mid * rnd.uniform(0.9, 1.1), mid * rnd.uniform(0.9, 1.1)
        h = max(o, c) + mid * rnd.uniform(0, 0.5)
        l = max(0.0, min(o, c) - mid * rnd.uniform(0, 0.5))
        out.append(Bar(start_time + i * step, o, h, l if l <= min(o, c) else min(o, c), c, rnd.randint(0, 10_000)))
    return out
