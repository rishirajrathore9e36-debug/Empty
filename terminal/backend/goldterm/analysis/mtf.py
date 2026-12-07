"""Multi-timeframe confluence.

Each timeframe gets one bias from one vote per FAMILY of indicators, because indicators built from the
same closes move together and must not be counted as independent confirmations:
  trend      EMA stack and MACD histogram (MACD is a difference of two EMAs)
  momentum   RSI and Stochastic (both read where the close sits in recent movement)
  structure  swing pattern and the last structure break
Within a family the members must agree to cast a vote; if they disagree the family votes 0.
Bollinger Bands, ATR, ADX and VWAP measure volatility, strength or location, not direction, so they are
reported but do not vote. The weighted view across timeframes uses weights you can configure.
Every sentence in the assessment comes from a fixed template filled with the measured facts."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence

from .bars import AnalysisError, Bar
from .config import AnalysisConfig
from .engine import Analysis, analyze
from .levels import PriorLevels, prior_levels

STEP_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}
DEFAULT_WEIGHTS = {"D1": 0.30, "H4": 0.25, "H1": 0.20, "M15": 0.15, "M5": 0.10}
ROLES = {"D1": "overall direction", "H4": "major structure and price zones", "H1": "intraday bias",
         "M15": "setup identification", "M5": "entry confirmation"}
ORDER = ("D1", "H4", "H1", "M30", "M15", "M5", "M1")        # longest first
RSI_BULL, RSI_BEAR = 55.0, 45.0
ADX_TRENDING = 25.0


def parse_weights(text: str) -> Dict[str, float]:
    """'D1:0.3,H4:0.25' -> {'D1': 0.3, 'H4': 0.25}. Refuses unknown timeframes and non-positive weights."""
    weights: Dict[str, float] = {}
    for part in (p.strip() for p in text.split(",") if p.strip()):
        name, sep, value = part.partition(":")
        name = name.strip().upper()
        if not sep or name not in STEP_SECONDS:
            raise AnalysisError("bad timeframe weight %r (use e.g. D1:0.30,H4:0.25)" % part)
        try:
            weight = float(value)
        except ValueError:
            raise AnalysisError("bad weight in %r" % part) from None
        if name in weights:
            raise AnalysisError("timeframe %s is given twice" % name)
        weights[name] = weight
    MtfConfig(weights=weights)      # validates the numbers
    return weights


@dataclass(frozen=True)
class MtfConfig:
    weights: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    setup_timeframe: str = "M15"
    confirm_timeframe: str = "M5"
    setup_lookback_bars: int = 12
    bias_threshold: float = 0.4
    min_families: int = 2

    def __post_init__(self) -> None:
        if not self.weights:
            raise AnalysisError("at least one timeframe weight is needed")
        for name, weight in self.weights.items():
            if name not in STEP_SECONDS:
                raise AnalysisError("unknown timeframe %r" % (name,))
            if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight <= 0:
                raise AnalysisError("the weight of %s must be a positive number: %r" % (name, weight))
        for name in (self.setup_timeframe, self.confirm_timeframe):
            if name not in STEP_SECONDS:
                raise AnalysisError("unknown timeframe %r" % (name,))
        if STEP_SECONDS[self.confirm_timeframe] >= STEP_SECONDS[self.setup_timeframe]:
            raise AnalysisError("the confirmation timeframe must be shorter than the setup timeframe")
        if isinstance(self.setup_lookback_bars, bool) or not isinstance(self.setup_lookback_bars, int) or self.setup_lookback_bars < 1:
            raise AnalysisError("setup_lookback_bars must be a whole number of at least 1")
        if isinstance(self.bias_threshold, bool) or not (isinstance(self.bias_threshold, (int, float)) and 0 < self.bias_threshold <= 1):
            raise AnalysisError("bias_threshold must be above 0 and at most 1")
        if isinstance(self.min_families, bool) or self.min_families not in (1, 2, 3):
            raise AnalysisError("min_families must be 1, 2 or 3")


def _agree(members: Dict[str, int]) -> Optional[int]:
    if not members:
        return None
    values = set(members.values())
    return next(iter(values)) if len(values) == 1 else 0


def family_votes(snap: dict) -> Dict[str, dict]:
    """One vote per family, +1 up, -1 down, 0 undecided, None when no member could be computed."""
    ind, st, close = snap["indicators"], snap["structure"], snap["close"]
    trend: Dict[str, int] = {}
    momentum: Dict[str, int] = {}
    structure: Dict[str, int] = {}
    e20, e50 = ind["ema"].get("20"), ind["ema"].get("50")
    if e20 is not None and e50 is not None:
        trend["ema_stack"] = 1 if close > e20 > e50 else -1 if close < e20 < e50 else 0
    hist = ind["macd"]["histogram"]
    if hist is not None:
        trend["macd"] = 1 if hist > 0 else -1 if hist < 0 else 0
    if ind["rsi"] is not None:
        momentum["rsi"] = 1 if ind["rsi"] > RSI_BULL else -1 if ind["rsi"] < RSI_BEAR else 0
    k, d = ind["stochastic"]["k"], ind["stochastic"]["d"]
    if k is not None and d is not None:
        momentum["stochastic"] = 1 if k > d else -1 if k < d else 0
    if st["state"] is not None:
        structure["swing_pattern"] = {"bullish": 1, "bearish": -1}.get(st["state"], 0)
    if st["trend"] is not None:
        structure["last_break"] = 1 if st["trend"] == "bullish" else -1
    return {name: {"vote": _agree(members), "members": members}
            for name, members in (("trend", trend), ("momentum", momentum), ("structure", structure))}


def bias_of(families: Dict[str, dict], cfg: MtfConfig):
    votes = [f["vote"] for f in families.values() if f["vote"] is not None]
    if len(votes) < cfg.min_families:
        return "insufficient_data", None
    score = sum(votes) / len(votes)
    return ("bullish" if score >= cfg.bias_threshold else "bearish" if score <= -cfg.bias_threshold else "neutral"), score


def _timeframe(tf: str, weight: float, analysis: Optional[Analysis], cfg: MtfConfig) -> dict:
    base = {"timeframe": tf, "role": ROLES.get(tf), "weight": weight}
    if analysis is None or not analysis.bars:
        return {**base, "status": "insufficient_data", "bars_used": 0, "bias": "insufficient_data", "score": None,
                "families": None, "reason": "no candles stored for this timeframe"}
    snap = analysis.at()
    families = family_votes(snap)
    bias, score = bias_of(families, cfg)
    adx = snap["indicators"]["adx"]["adx"]
    dealing = snap["structure"]["dealing_range"]
    out = {**base, "status": "ok" if score is not None else "insufficient_data", "bars_used": snap["bars_used"],
           "as_of": snap["as_of"], "close": snap["close"], "bias": bias, "score": score, "families": families,
           "trend_strength": {"adx": adx, "trending": None if adx is None else adx >= ADX_TRENDING},
           "volatility": snap["regime"]["volatility"],
           "structure": {"state": snap["structure"]["state"], "trend": snap["structure"]["trend"],
                         "last_break": snap["structure"]["last_break"]},
           "premium_discount": None if dealing is None else dealing["zone"]}
    if score is None:
        out["reason"] = "fewer than %d families could vote (%d bars)" % (cfg.min_families, snap["bars_used"])
    return out


def combine(per: Mapping[str, dict], cfg: MtfConfig) -> dict:
    """Weighted view across timeframes from their per-timeframe results (a pure function of them).
    Only timeframes with status "ok" count. Weights are used as given, divided by the weight present."""
    names = [tf for tf in ORDER if tf in per]
    usable = [tf for tf in names if per[tf]["status"] == "ok"]
    total = sum(cfg.weights[tf] for tf in usable)
    if total > 0:
        score = sum(cfg.weights[tf] * per[tf]["score"] for tf in usable) / total
        label = "bullish" if score >= cfg.bias_threshold else "bearish" if score <= -cfg.bias_threshold else "neutral"
        agreement = (sum(cfg.weights[tf] for tf in usable if per[tf]["bias"] == label) / total
                     if label != "neutral" else None)
        overall = {"bias": label, "score": score, "agreement": agreement, "timeframes_used": usable}
    else:
        overall = {"bias": "insufficient_data", "score": None, "agreement": None, "timeframes_used": []}
    directional = [tf for tf in usable if per[tf]["bias"] in ("bullish", "bearish")]
    conflicts = [{"higher": a, "lower": b, "higher_bias": per[a]["bias"], "lower_bias": per[b]["bias"]}
                 for i, a in enumerate(directional) for b in directional[i + 1:] if per[a]["bias"] != per[b]["bias"]]
    return {"overall": overall, "conflicts": conflicts, "aligned": len(directional) >= 2 and not conflicts}


def _setup(analyses: Dict[str, Analysis], cfg: MtfConfig) -> dict:
    base = {"timeframe": cfg.setup_timeframe, "confirm_timeframe": cfg.confirm_timeframe,
            "lookback_bars": cfg.setup_lookback_bars, "direction": None, "sweep": None, "confirmation": None}
    a = analyses.get(cfg.setup_timeframe)
    if a is None or not a.bars:
        return {**base, "status": "unavailable"}
    t = len(a.bars) - 1
    sweeps = [s for s in a.structure.sweeps if t - cfg.setup_lookback_bars < s.index <= t]
    if not sweeps:
        return {**base, "status": "none"}
    sweep = sweeps[-1]
    direction = "bullish" if sweep.side == "low" else "bearish"
    closed_at = a.bars[sweep.index].time + STEP_SECONDS[cfg.setup_timeframe]
    confirmation = None
    c = analyses.get(cfg.confirm_timeframe)
    if c is not None and c.bars:
        want = "up" if direction == "bullish" else "down"
        for b in c.structure.breaks:
            # the confirming candle must open after the sweep candle has closed, so it is wholly later
            if b.direction == want and c.bars[b.index].time >= closed_at:
                confirmation = {"kind": b.kind, "direction": b.direction, "time": c.bars[b.index].time, "level": b.level}
                break
    return {**base, "status": "confirmed" if confirmation else "awaiting_confirmation", "direction": direction,
            "sweep": {"side": sweep.side, "time": a.bars[sweep.index].time, "level": sweep.level,
                      "extent": sweep.extent, "of_equal_level": sweep.of_equal_level, "bars_ago": t - sweep.index},
            "confirmation": confirmation}


def _assessment(overall: dict, setup: dict, cfg: MtfConfig) -> dict:
    bias = overall["bias"]
    if bias == "insufficient_data":
        return {"code": "insufficient_data", "text": "Not enough stored candles to judge a bias."}
    tf, n = cfg.setup_timeframe, cfg.setup_lookback_bars
    if setup["status"] == "unavailable":
        return {"code": "bias_only", "text": "Overall bias is %s. There are no %s candles to look for a setup." % (bias, tf)}
    if setup["status"] == "none":
        return {"code": "no_setup", "text": "Overall bias is %s. No liquidity sweep on %s in the last %d bars." % (bias, tf, n)}
    direction, confirmed = setup["direction"], setup["status"] == "confirmed"
    tail = ("confirmed on %s" if confirmed else "not yet confirmed on %s") % cfg.confirm_timeframe
    suffix = "confirmed" if confirmed else "awaiting"
    if bias == direction:
        return {"code": "setup_with_bias_" + suffix,
                "text": "Potential %s setup in line with the %s overall bias, %s." % (direction, bias, tail)}
    if bias == "neutral":
        return {"code": "setup_neutral_bias_" + suffix,
                "text": "Potential %s setup while the overall bias is neutral, %s." % (direction, tail)}
    return {"code": "setup_against_bias_" + suffix,
            "text": "Potential %s setup against the %s overall bias, %s." % (direction, bias, tail)}


def mtf_report(frames: Mapping[str, Sequence[Bar]], config: Optional[AnalysisConfig] = None,
               mtf: Optional[MtfConfig] = None) -> dict:
    """The confluence report from stored bars per timeframe (oldest first). A timeframe with no bars
    is reported as such and left out of the weighted view. Nothing is guessed."""
    cfg, mtf = config or AnalysisConfig(), mtf or MtfConfig()
    analyses: Dict[str, Analysis] = {}
    for tf in set(mtf.weights) | {mtf.setup_timeframe, mtf.confirm_timeframe}:
        if frames.get(tf):
            analyses[tf] = analyze(frames[tf], cfg, STEP_SECONDS[tf])
    names = [tf for tf in ORDER if tf in mtf.weights]
    per = {tf: _timeframe(tf, float(mtf.weights[tf]), analyses.get(tf), mtf) for tf in names}

    combined = combine(per, mtf)
    overall, conflicts = combined["overall"], combined["conflicts"]
    setup = _setup(analyses, mtf)

    closes = [a.bars[-1].time + STEP_SECONDS[tf] for tf, a in analyses.items() if a.bars]
    as_of = max(closes) if closes else None
    levels: Optional[PriorLevels] = None
    if as_of is not None and frames.get("D1"):
        levels = prior_levels(frames["D1"], as_of)
    return {
        "as_of": as_of,
        "timeframes": per,
        "overall": overall,
        "aligned": combined["aligned"],
        "conflicts": conflicts,
        "setup": setup,
        "assessment": _assessment(overall, setup, mtf),
        "levels": None if levels is None else levels.as_dict(),
        "warnings": ["%s: no candles stored" % tf for tf in names if per[tf]["bars_used"] == 0],
        "parameters": {"weights": dict(mtf.weights), "setup_timeframe": mtf.setup_timeframe,
                       "confirm_timeframe": mtf.confirm_timeframe, "setup_lookback_bars": mtf.setup_lookback_bars,
                       "bias_threshold": mtf.bias_threshold, "min_families": mtf.min_families,
                       "rsi_bull": RSI_BULL, "rsi_bear": RSI_BEAR, "adx_trending": ADX_TRENDING},
    }
