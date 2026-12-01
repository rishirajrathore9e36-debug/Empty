"""Safety endpoints. Safe-direction actions (engage the kill switch, disarm) need no token.
Everything that could widen what the system may do needs the admin token."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..core import Core
from .deps import client_label, get_core, require_admin

router = APIRouter(prefix="/api/safety", tags=["safety"])


class ReasonBody(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class ModeBody(BaseModel):
    mode: str = Field(min_length=1, max_length=40)


class ArmBody(BaseModel):
    code: str = Field(min_length=1, max_length=64)


def _bad_request(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("")
def get_status(core: Core = Depends(get_core)) -> dict:
    return core.kernel.status()


@router.post("/kill-switch/engage")
def engage(body: ReasonBody, request: Request, core: Core = Depends(get_core)) -> dict:
    try:
        return core.kernel.engage_kill_switch(body.reason, "api@" + client_label(request))
    except ValueError as exc:
        raise _bad_request(exc)


@router.post("/kill-switch/release")
def release(body: ReasonBody, actor: str = Depends(require_admin), core: Core = Depends(get_core)) -> dict:
    try:
        return core.kernel.release_kill_switch(body.reason, actor)
    except ValueError as exc:
        raise _bad_request(exc)


@router.post("/mode")
def set_mode(body: ModeBody, actor: str = Depends(require_admin), core: Core = Depends(get_core)) -> dict:
    try:
        return core.kernel.set_mode(body.mode, actor)
    except ValueError as exc:
        raise _bad_request(exc)


@router.post("/live/request-arm")
def request_arm(actor: str = Depends(require_admin), core: Core = Depends(get_core)) -> dict:
    """The one-time code is printed to the server log. It is not in this response."""
    return core.kernel.request_arm(actor)


@router.post("/live/arm")
def arm(body: ArmBody, actor: str = Depends(require_admin), core: Core = Depends(get_core)) -> dict:
    return core.kernel.confirm_arm(body.code, actor)


@router.post("/live/disarm")
def disarm(request: Request, core: Core = Depends(get_core)) -> dict:
    return core.kernel.disarm("disarm requested over the API", "api@" + client_label(request))
