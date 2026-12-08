"""Puts every indicator, the market structure and the regime into one Analysis, and says what was
known at the close of any bar t (Analysis.at). The series are computed over all the bars given. The
snapshot only reads values stamped at or before t, which is what the look-ahead test checks."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Sequence

from . import indicators as ind
from . import regime, structure
from .bars import AnalysisError, Bar, validate_series
from .config import AnalysisConfig

VWAP_MAX_STEP_SECONDS = 3600     # VWAP is reported for one-hour or shorter bars only


@dataclass
class Analysis:
    bars: List[Bar]
    config: AnalysisConfig
    step_seconds: Optional[int]
    ema: Dict[int, ind.Series]
    rsi: ind.Series
    macd: ind.Macd
    atr: ind.Series
    atr_sma: ind.Series
    bollinger: ind.Bollinger
    stochastic: ind.Stochastic
    adx: ind.Adx
    vwap: Optional[ind.Series]
    structure: structure.StructureResult
    regime: regime.RegimeResult

    def at(self, t: Optional[int] = None) -> dict:
        """Everything known at the close of bar t (default: the last bar). Values that cannot be
        computed yet are None."""
        n = len(self.bars)
        if n == 0:
            raise AnalysisError("there are no bars to analyse")
        if t is None:
            t = n - 1
        if isinstance(t, bool) or not isinstance(t, int) or not 0 <= t < n:
            raise AnalysisError("bar index %r is outside 0..%d" % (t, n - 1))
        bar, step = self.bars[t], self.step_seconds
        b, s, a = self.bollinger, self.stochastic, self.adx
        return {
            "as_of": {"index": t, "time": bar.time, "close_time": None if step is None else bar.time + step},
            "bars_used": t + 1,
            "close": bar.close,
            "indicators": {
                "ema": {str(p): series[t] for p, series in self.ema.items()},
                "rsi": self.rsi[t],
                "macd": {"macd": self.macd.macd[t], "signal": self.macd.signal[t], "histogram": self.macd.histogram[t]},
                "atr": {"wilder": self.atr[t], "sma": self.atr_sma[t]},
                "bollinger": {"middle": b.middle[t], "upper": b.upper[t], "lower": b.lower[t],
                              "percent_b": b.percent_b[t], "bandwidth": b.bandwidth[t]},
                "stochastic": {"k": s.k[t], "d": s.d[t]},
                "adx": {"adx": a.adx[t], "plus_di": a.plus_di[t], "minus_di": a.minus_di[t]},
                "vwap": {"value": None if self.vwap is None else self.vwap[t], "applicable": self.vwap is not None,
                         "basis": None if self.vwap is None else "tick volume, restarts at 00:00 UTC"},
            },
            "structure": structure.snapshot(self.structure, self.bars, t, self.config),
            "regime": regime.snapshot(self.regime, self.bars, t, self.config),
            "parameters": asdict(self.config),
        }

    def overlay(self) -> dict:
        """What a chart needs in order to draw this analysis over every bar given. Nothing here is a new
        calculation: each EMA is the series that `at` reads (one value per bar, None while it cannot be
        computed yet), the swings, breaks and sweeps are the events the structure analysis found, each with the
        open time of the bar it belongs to, and the dealing range and open equal levels are the ones `at`
        reports for the last bar. A swing carries the time of the bar at which it first became known, which is
        later than the bar it marks."""
        n = len(self.bars)
        if n == 0:
            raise AnalysisError("there are no bars to analyse")
        times = [b.time for b in self.bars]
        res = self.structure
        known = self.at()["structure"]
        dealing = known["dealing_range"]
        return {
            "times": times,
            "ema": {str(p): list(series) for p, series in self.ema.items()},
            "swings": [{"kind": s.kind, "time": times[s.index], "price": s.price, "confirmed_time": times[s.confirmed_at]}
                       for s in res.swings],
            "breaks": [{"kind": b.kind, "direction": b.direction, "time": times[b.index], "level": b.level,
                        "swing_time": times[b.swing_index]} for b in res.breaks],
            "sweeps": [{"side": s.side, "time": times[s.index], "level": s.level, "of_equal_level": s.of_equal_level}
                       for s in res.sweeps],
            "dealing_range": None if dealing is None else {"high": dealing["high"], "low": dealing["low"],
                                                           "equilibrium": dealing["equilibrium"], "zone": dealing["zone"]},
            "equal_levels": [{"side": e["side"], "level": e["level"]} for e in known["equal_levels"]],
        }


def analyze(bars: Sequence[Bar], config: Optional[AnalysisConfig] = None,
            step_seconds: Optional[int] = None) -> Analysis:
    """Compute every series over `bars` (oldest first). step_seconds is the timeframe's length, when known."""
    cfg = config or AnalysisConfig()
    if step_seconds is not None and (isinstance(step_seconds, bool) or not isinstance(step_seconds, int) or step_seconds < 1):
        raise AnalysisError("step_seconds must be a positive whole number: %r" % (step_seconds,))
    bars = list(bars)
    validate_series(bars)
    closes = [b.close for b in bars]
    atr = ind.atr(bars, cfg.atr_period)
    use_vwap = step_seconds is not None and step_seconds <= VWAP_MAX_STEP_SECONDS
    return Analysis(
        bars, cfg, step_seconds,
        ema={p: ind.ema(closes, p) for p in cfg.ema_periods},
        rsi=ind.rsi(closes, cfg.rsi_period),
        macd=ind.macd(closes, *cfg.macd),
        atr=atr,
        atr_sma=ind.atr_sma(bars, cfg.atr_period),
        bollinger=ind.bollinger(closes, cfg.bollinger_period, cfg.bollinger_k),
        stochastic=ind.stochastic(bars, *cfg.stochastic),
        adx=ind.adx(bars, cfg.adx_period),
        vwap=ind.vwap(bars) if use_vwap else None,
        structure=structure.analyze_structure(bars, cfg, atr),
        regime=regime.analyze_regime(bars, cfg, atr),
    )
