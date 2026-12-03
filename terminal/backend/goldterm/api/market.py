"""Market data endpoints. Prices and candles are read-only. The account snapshot and candle syncing
need the admin token. When data is unavailable the answer is a 503 with a state, never a guess."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..core import Core
from .deps import get_core, require_admin

router = APIRouter(prefix="/api/market", tags=["market"])

Timeframe = Literal["M1", "M5", "M15", "M30", "H1", "H4", "D1"]


class SyncBody(BaseModel):
    timeframe: Timeframe
    count: int = Field(default=500, ge=1, le=5000)


@router.get("/status")
def status(core: Core = Depends(get_core)) -> dict:
    return core.market.status()


@router.get("/tick")
def tick(core: Core = Depends(get_core)) -> dict:
    return core.market.fetch_tick()


@router.get("/symbol")
def symbol(core: Core = Depends(get_core)) -> dict:
    return core.market.fetch_symbol()


@router.get("/account", dependencies=[Depends(require_admin)])
def account(core: Core = Depends(get_core)) -> dict:
    return core.market.fetch_account()


@router.get("/candles")
def candles(timeframe: Timeframe = "M1", limit: int = Query(default=500, ge=1, le=5000),
            core: Core = Depends(get_core)) -> dict:
    return core.market.read_candles(timeframe, limit)


@router.post("/candles/sync", dependencies=[Depends(require_admin)])
async def sync_candles(body: SyncBody, core: Core = Depends(get_core)) -> dict:
    return await run_in_threadpool(core.market.sync_candles, body.timeframe, body.count)
