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

    try:
        broker, market_data = core.market.components()
    except Exception as exc:
        broker = market_data = {"status": "error", "detail": type(exc).__name__}

    try:
        macro = core.macro.component()
    except Exception as exc:
        macro = {"status": "error", "detail": type(exc).__name__}

    blockers = ["execution: not built yet (Stage 10)"]
    if database["status"] != "ok":
        blockers.append("database: %s" % database["status"])
    if safety.get("kill_switch", {}).get("engaged", True):
        blockers.append("safety: kill switch engaged or unreadable")
    for name, part in (("broker", broker), ("market_data", market_data)):
        if part["status"] != "ok":
            blockers.append("%s: %s" % (name, part["status"]))
    return {
        "status": "ok" if database["status"] == "ok" and "kill_switch" in safety else "error",
        "version": __version__,
        "time_utc": iso(core.clock()),
        "database": database,
        "safety": safety,
        "broker": broker,
        "market_data": market_data,
        "macro": macro,
        "agent": _AGENT,
        "trading_ready": {"ready": not blockers, "blockers": blockers},
    }
