"""Read access to the activity log."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from ..core import Core
from ..events.bus import LEVELS
from .deps import get_core

router = APIRouter()


@router.get("/api/events")
def list_events(since: Optional[int] = Query(default=None, ge=0),
                limit: int = Query(default=200, ge=1, le=1000),
                type_prefix: Optional[str] = Query(default=None, max_length=96),
                level: Optional[str] = Query(default=None),
                core: Core = Depends(get_core)) -> dict:
    """With `since`, events after that sequence number, oldest first. Without it, the newest `limit`."""
    if level is not None and level not in LEVELS:
        raise HTTPException(status_code=422, detail="level must be one of: " + ", ".join(LEVELS))
    if since is None:
        rows = core.bus.read_latest(limit, type_prefix, level)
    else:
        rows = core.bus.read_since(since, limit, type_prefix, level)
    return {"events": [r.as_dict() for r in rows], "last_seq": core.bus.last_seq()}
