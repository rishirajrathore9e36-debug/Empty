"""Health: what works, and, just as important, what is not connected."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text

from .. import __version__
from ..core import Core
from ..timeutil import iso
from .deps import get_core

router = APIRouter()

# Not built yet. These are reported as they are, never as healthy.
_BROKER = {"status": "not_configured",
           "detail": "No MT5 bridge exists yet (Stage 3). No account, position or order data is available."}
_MARKET_DATA = {"status": "unavailable",
                "detail": "No market data source is connected (Stage 3). No price is shown or estimated."}
_MACRO = {"status": "unavailable", "detail": "No macro provider is configured (Stage 6)."}
_AGENT = {"status": "not_configured", "detail": "The Claude agent is not built yet (Stage 7)."}


@router.get("/api/health")
def health(core: Core = Depends(get_core)) -> dict:
    database = {"status": "ok", "dialect": core.engine.dialect.name}
    try:
        with core.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        database["last_event_seq"] = core.bus.last_seq()
    except Exception as exc:
        database = {"status": "error", "dialect": core.engine.dialect.name, "detail": type(exc).__name__}
    try:
        safety = core.kernel.status()
    except Exception as exc:
        safety = {"status": "error", "detail": type(exc).__name__}

    blockers = []
    if database["status"] != "ok":
        blockers.append("database: %s" % database["status"])
    if safety.get("kill_switch", {}).get("engaged", True):
        blockers.append("safety: kill switch engaged or unreadable")
    for name, part in (("broker", _BROKER), ("market_data", _MARKET_DATA)):
        if part["status"] != "ok":
            blockers.append("%s: %s" % (name, part["status"]))
    return {
        "status": "ok" if database["status"] == "ok" and "kill_switch" in safety else "error",
        "version": __version__,
        "time_utc": iso(core.clock()),
        "database": database,
        "safety": safety,
        "broker": _BROKER,
        "market_data": _MARKET_DATA,
        "macro": _MACRO,
        "agent": _AGENT,
        "trading_ready": {"ready": not blockers, "blockers": blockers},
    }
