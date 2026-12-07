"""Technical analysis and market structure (Stage 5).

This package is pure. It uses the standard library only, and it imports no other goldterm package
(tests/test_layering.py enforces that). It has no database, network or clock, so the same bars
always give the same answer and every number can be checked by hand against the OHLC data.

Nothing here is estimated. A value that cannot be computed yet (a warm-up period, a flat window,
missing volume) is None, never a default. Every event is stamped with the bar index at which it
became known, so nothing looks ahead (see engine.Analysis.at and tests/test_analysis_poison.py).
The formulas are written down in terminal/docs/indicators.md.
"""
from .bars import AnalysisError, Bar, bars_from_candles, validate_series
from .config import AnalysisConfig
from .engine import Analysis, analyze
from .levels import PriorLevels, prior_levels
from .mtf import DEFAULT_WEIGHTS, STEP_SECONDS, MtfConfig, mtf_report

__all__ = ["Analysis", "AnalysisConfig", "AnalysisError", "Bar", "DEFAULT_WEIGHTS", "MtfConfig", "PriorLevels",
           "STEP_SECONDS", "analyze", "bars_from_candles", "mtf_report", "prior_levels", "validate_series"]
