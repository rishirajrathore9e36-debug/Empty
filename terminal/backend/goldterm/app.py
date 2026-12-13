"""FastAPI application factory.

Run with:  uvicorn goldterm.app:create_app --factory --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import __version__
from .api import analysis, events, health, macro, market, safety, ws
from .config import Settings
from .core import Core, build_core
from .marketdata.errors import MarketDataError
from .marketdata.service import next_delay
from .safety.kernel import SafetyDenied

log = logging.getLogger("goldterm.app")


def _on_startup(core: Core) -> None:
    s = core.settings
    core.kernel.startup_reset()
    core.bus.publish("system", "system.startup", "Backend started", "info", {
        "version": __version__,
        "default_mode": s.default_mode,
        "allow_live": s.allow_live,
        "allow_real_account": s.allow_real_account,
        "admin_token_configured": s.admin_token is not None,
        "database_dialect": core.engine.dialect.name,
    })


def _on_shutdown(core: Core) -> None:
    try:
        core.bus.publish("system", "system.shutdown", "Backend stopping", "info", {})
    finally:
        core.close()


async def _market_loop(core: Core) -> None:
    """Polls the bridge so connection loss, stale ticks and the server clock are noticed even when
    nobody is looking at the dashboard. Slows down (up to 30 s) while the bridge is failing."""
    failures = 0
    while True:
        try:
            result = await run_in_threadpool(core.market.run_cycle)
            failures = 0 if result.get("ok") else failures + 1
        except Exception:  # run_cycle does not raise; this keeps the loop alive whatever happens
            log.exception("market data poll failed")
            failures += 1
        await asyncio.sleep(next_delay(core.settings.market_poll_seconds, failures))


def create_app(settings: Optional[Settings] = None, *, clock: Optional[Callable[[], datetime]] = None,
               approval_verifier: Optional[Callable[[str], bool]] = None,
               market_client=None, macro_series_provider=None, macro_calendar_provider=None) -> FastAPI:
    settings = settings or Settings.from_env()
    core = build_core(settings, clock=clock, approval_verifier=approval_verifier, market_client=market_client,
                      macro_series_provider=macro_series_provider, macro_calendar_provider=macro_calendar_provider)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await run_in_threadpool(_on_startup, core)
        poller = None
        if core.market.configured and settings.market_poll_seconds > 0:
            poller = asyncio.create_task(_market_loop(core))
        try:
            yield
        finally:
            if poller is not None:
                poller.cancel()
                await asyncio.gather(poller, return_exceptions=True)
            await run_in_threadpool(_on_shutdown, core)

    app = FastAPI(title="Gold Terminal API", version=__version__, lifespan=lifespan)
    app.state.core = core
    app.include_router(health.router)
    app.include_router(events.router)
    app.include_router(market.router)
    app.include_router(analysis.router)
    app.include_router(macro.router)
    app.include_router(safety.router)
    app.include_router(ws.router)

    @app.exception_handler(SafetyDenied)
    async def _safety_denied(_request: Request, exc: SafetyDenied) -> JSONResponse:
        return JSONResponse(status_code=409, content={"denied": True, "reasons": exc.reasons})

    @app.exception_handler(MarketDataError)
    async def _market_error(_request: Request, exc: MarketDataError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"state": exc.state, "detail": exc.detail})

    if settings.frontend_dir is not None:
        # Mounted last so every API and WebSocket route above wins. The dashboard is plain static files.
        app.mount("/", StaticFiles(directory=str(settings.frontend_dir), html=True), name="dashboard")

    return app
