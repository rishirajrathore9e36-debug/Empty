"""Technical analysis endpoints (Stage 5). Read-only: they read the candles the market data layer has already
stored, run the pure analysis package on them and return what it measured. Nothing is fetched from the broker,
estimated or filled in. With no stored candles the answer says insufficient_data; stored candles that fail
validation are refused with a 503 instead of being repaired."""
from __future__ import annotations

from dataclasses import asdict
from typing import Dict, List

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from ..analysis import AnalysisConfig, AnalysisError, MtfConfig, STEP_SECONDS, analyze, bars_from_candles, mtf_report
from ..core import Core
from .deps import get_core
from .market import Timeframe

router = APIRouter(prefix="/api/analysis", tags=["analysis"])

NO_CANDLES = "no candles stored for this timeframe"


def _offset_warning(timeframe: str, assumed: int, total: int) -> List[str]:
    if not assumed:
        return []
    return ["%s: %d of %d candles use an assumed server-time offset, so their times may be shifted"
            % (timeframe, assumed, total)]


def _invalid(timeframe: str, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={
        "state": "invalid_candles",
        "detail": "the stored %s candles failed validation and were not analysed: %s" % (timeframe, exc)})


# Declared before "/{timeframe}" so that "mtf" is not read as a timeframe.
@router.get("/mtf")
def multi_timeframe(limit: int = Query(default=500, ge=1, le=5000), core: Core = Depends(get_core)):
    """The confluence report across timeframes: one bias per timeframe from one vote per family of indicators,
    the weighted overall view, the conflicts between timeframes, the M15 sweep with its M5 confirmation, and the
    previous day and week levels. The weights come from GT_MTF_WEIGHTS."""
    cfg = AnalysisConfig()
    mtf = MtfConfig(weights=core.settings.mtf_weight_map())
    wanted = sorted(set(mtf.weights) | {mtf.setup_timeframe, mtf.confirm_timeframe}, key=lambda tf: STEP_SECONDS[tf])
    frames, data, warnings = {}, {}, []
    for tf in wanted:
        stored = core.market.read_candles(tf, limit)
        try:
            frames[tf] = bars_from_candles(stored["bars"])
        except AnalysisError as exc:
            return _invalid(tf, exc)
        data[tf] = {"bars": stored["count"], "assumed_offset_bars": stored["assumed_offset_bars"]}
        warnings += _offset_warning(tf, stored["assumed_offset_bars"], stored["count"])
    report = mtf_report(frames, cfg, mtf)
    report["warnings"] = report["warnings"] + warnings
    return {"symbol": core.settings.symbol, "data": data, "analysis_parameters": asdict(cfg), **report}


@router.get("/{timeframe}")
def one_timeframe(timeframe: Timeframe, limit: int = Query(default=500, ge=1, le=5000),
                  core: Core = Depends(get_core)):
    """Every indicator, the market structure and the volatility regime as they stood at the close of the newest
    stored candle of this timeframe. A value that cannot be computed yet is null."""
    stored = core.market.read_candles(timeframe, limit)
    head: Dict[str, object] = {"symbol": stored["symbol"], "timeframe": timeframe, "bars_used": stored["count"],
                               "assumed_offset_bars": stored["assumed_offset_bars"]}
    if not stored["bars"]:
        return {**head, "status": "insufficient_data", "warnings": [NO_CANDLES], "analysis": None}
    try:
        bars = bars_from_candles(stored["bars"])
    except AnalysisError as exc:
        return _invalid(timeframe, exc)
    result = analyze(bars, AnalysisConfig(), STEP_SECONDS[timeframe])
    return {**head, "status": "ok",
            "warnings": _offset_warning(timeframe, stored["assumed_offset_bars"], stored["count"]),
            "analysis": result.at()}
