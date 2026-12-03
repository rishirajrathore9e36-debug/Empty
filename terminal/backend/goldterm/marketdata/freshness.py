"""How old is the newest tick, in the bridge's own clock? Fresh, delayed, stale, or clock_error."""
from __future__ import annotations

import math
from typing import Optional

FRESH = "fresh"
DELAYED = "delayed"
STALE = "stale"
CLOCK_ERROR = "clock_error"
UNKNOWN = "unknown"

# A tick a few seconds "in the future" is clock jitter. Further than this it is a clock problem.
CLOCK_TOLERANCE_SECONDS = 5.0


def classify(age_seconds: Optional[float], fresh_limit: float, stale_limit: float) -> str:
    """fresh: up to fresh_limit. delayed: up to stale_limit. stale: older. clock_error: from the future.
    unknown: the age cannot be computed (no usable server-time offset)."""
    if age_seconds is None or not math.isfinite(age_seconds):
        return UNKNOWN
    if age_seconds < -CLOCK_TOLERANCE_SECONDS:
        return CLOCK_ERROR
    if age_seconds <= fresh_limit:
        return FRESH
    if age_seconds <= stale_limit:
        return DELAYED
    return STALE
