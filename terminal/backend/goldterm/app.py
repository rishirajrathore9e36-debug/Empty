"""FastAPI application factory.

Run with:  uvicorn goldterm.app:create_app --factory --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime
from typing import Callable, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import __version__
from .api import events, health, safety, ws
from .config import Settings
from .core import Core, build_core
from .safety.kernel import SafetyDenied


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


def create_app(settings: Optional[Settings] = None, *, clock: Optional[Callable[[], datetime]] = None,
               approval_verifier: Optional[Callable[[str], bool]] = None) -> FastAPI:
    settings = settings or Settings.from_env()
    core = build_core(settings, clock=clock, approval_verifier=approval_verifier)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await run_in_threadpool(_on_startup, core)
        try:
            yield
        finally:
            await run_in_threadpool(_on_shutdown, core)

    app = FastAPI(title="Gold Terminal API", version=__version__, lifespan=lifespan)
    app.state.core = core
    app.include_router(health.router)
    app.include_router(events.router)
    app.include_router(safety.router)
    app.include_router(ws.router)

    @app.exception_handler(SafetyDenied)
    async def _safety_denied(_request: Request, exc: SafetyDenied) -> JSONResponse:
        return JSONResponse(status_code=409, content={"denied": True, "reasons": exc.reasons})

    return app
