"""Everything the market data layer can refuse or fail at, with a short machine-readable state."""
from __future__ import annotations

from typing import Optional


class MarketDataError(Exception):
    """Base class. `state` is a short reason code, `detail` is a sentence a person can read."""

    state = "error"

    def __init__(self, detail: str, state: Optional[str] = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if state:
            self.state = state


class NotConfigured(MarketDataError):
    state = "not_configured"


class OffsetUnknown(MarketDataError):
    """The broker's server-time offset from UTC is not confirmed, so times cannot be corrected."""

    state = "offset_unknown"


class BridgeError(MarketDataError):
    state = "bridge_error"


class BridgeUnavailable(BridgeError):
    """The bridge could not be reached (network down, bridge stopped, timeout)."""

    state = "bridge_unreachable"


class Mt5Down(BridgeError):
    """The bridge answered, but MT5 behind it is not running or not connected to the broker."""

    state = "mt5_unavailable"


class BridgeAuthError(BridgeError):
    state = "auth_failed"


class BridgeBadResponse(BridgeError):
    """The reply was unsigned, forged, malformed or failed validation. Nothing from it is used."""

    state = "bad_response"


class BridgeHTTPError(BridgeError):
    """A correctly signed error reply (for example no data, unknown symbol, symbol not allowed)."""

    def __init__(self, status: int, code: Optional[str], detail: str) -> None:
        super().__init__(detail, state=code or "http_%d" % status)
        self.status = status
        self.code = code


class NoData(MarketDataError):
    """The bridge is fine but has nothing to give (no tick yet, history still downloading)."""

    state = "no_data"
