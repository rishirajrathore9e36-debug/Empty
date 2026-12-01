"""/ws/activity: replay stored events after a cursor, then follow live.

The server never pushes events from memory. When woken it reads the rows after the connection's
cursor from the database, so delivery is ordered, has no gaps and no duplicates, and a client
that reconnects with `since=<last seq it saw>` resumes exactly where it stopped.
"""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from ..timeutil import iso

router = APIRouter()
PAGE = 500


@router.websocket("/ws/activity")
async def activity_stream(ws: WebSocket,
                          since: Optional[int] = Query(default=None, ge=0),
                          type_prefix: Optional[str] = Query(default=None, max_length=96)) -> None:
    core = ws.app.state.core
    origin = ws.headers.get("origin")
    if origin is not None and origin not in core.settings.allowed_origins:
        await ws.close(code=1008)  # a web page from another origin may not read the stream
        return
    await ws.accept()
    subscription = core.bus.subscribe()
    gone = asyncio.Event()

    async def watch_client() -> None:
        try:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
        except Exception:
            pass
        finally:
            gone.set()
            subscription.event.set()

    watcher = asyncio.create_task(watch_client())
    try:
        last_seq = await run_in_threadpool(core.bus.last_seq)
        cursor = last_seq if since is None else since
        cursor_reset = cursor > last_seq  # the client remembers a newer database than this one
        if cursor_reset:
            cursor = last_seq
        await ws.send_json({"kind": "hello", "server_time": iso(core.clock()), "last_seq": last_seq,
                            "resume_from": cursor, "cursor_reset": cursor_reset})
        while not gone.is_set():
            subscription.event.clear()  # clear before reading: a publish during the read re-sets it
            rows = await run_in_threadpool(core.bus.read_since, cursor, PAGE, type_prefix)
            for record in rows:
                await ws.send_json({"kind": "event", "event": record.as_dict()})
                cursor = record.seq
            if len(rows) == PAGE:
                continue
            try:
                await asyncio.wait_for(subscription.event.wait(), timeout=core.settings.ws_heartbeat_seconds)
            except asyncio.TimeoutError:
                if not gone.is_set():
                    await ws.send_json({"kind": "heartbeat", "server_time": iso(core.clock()),
                                        "cursor": cursor})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        subscription.close()
        watcher.cancel()
