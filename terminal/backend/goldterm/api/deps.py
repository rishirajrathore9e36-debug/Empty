"""Shared request helpers: the core object and admin-token authentication."""
from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, HTTPException, Request

from ..core import Core


def get_core(request: Request) -> Core:
    return request.app.state.core


def client_label(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def require_admin(request: Request, x_admin_token: Optional[str] = Header(default=None)) -> str:
    """Refuse unless the request carries the configured admin token.

    With no token configured the endpoint refuses (503). It never opens up."""
    core = get_core(request)
    expected = core.settings.admin_token
    if not expected:
        _audit(core, request, "admin token is not configured on the server")
        raise HTTPException(status_code=503, detail="admin token is not configured on the server "
                                                    "(set GT_ADMIN_TOKEN); this action is refused")
    if not x_admin_token or not hmac.compare_digest(x_admin_token.encode("utf-8"), expected.encode("utf-8")):
        _audit(core, request, "missing token" if not x_admin_token else "invalid token")
        raise HTTPException(status_code=401, detail="invalid or missing X-Admin-Token")
    return "admin@" + client_label(request)


def _audit(core: Core, request: Request, why: str) -> None:
    try:  # never record the token itself
        core.bus.publish("api", "api.auth.denied", "Admin action refused: " + why, "warning",
                         {"path": request.url.path, "client": client_label(request), "reason": why})
    except Exception:
        pass
