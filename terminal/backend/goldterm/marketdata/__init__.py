"""Real market data from the MT5 bridge: ticks, candles, symbol specification, account snapshot.

Nothing in this package invents a value. When data is missing the answer is a state
(not_configured, disconnected, stale, offset_unknown), never a placeholder price."""
from .errors import MarketDataError
from .service import MarketDataService

__all__ = ["MarketDataService", "MarketDataError"]
