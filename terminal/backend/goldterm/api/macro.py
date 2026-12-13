"""Macro endpoints (Stage 6). Read-only and open like the market and analysis ones: nothing here changes any
state, and no token is needed. Where data is missing the answer says "unavailable" and why."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from starlette.concurrency import run_in_threadpool

from ..core import Core
from ..macro.bias import MacroBias
from ..macro.catalog import CATEGORY_RELEVANCE, MISSING_TOPICS, RELEVANCE, SERIES
from ..macro.providers.fred import FRED_NOTICE, TERMS_URL
from ..macro.restrictions import Restriction
from ..macro.types import CalendarData, CalendarEvent, SeriesData
from ..timeutil import iso
from .deps import get_core

router = APIRouter(prefix="/api/macro", tags=["macro"])

HISTORY_SHOWN = 24
REJECTED_SHOWN = 50


def _when(moment: Optional[datetime]) -> Optional[str]:
    return iso(moment) if moment is not None else None


def _provider(core: Core) -> dict:
    macro = core.macro
    return {"name": macro.provider_name, "source": macro.source or None, "notice": macro.notice or None,
            "terms_url": TERMS_URL if macro.provider_name == "fred" else None,
            "refresh_seconds": macro.refresh_seconds}


def _series_item(spec, data: SeriesData) -> dict:
    obs = data.observations
    latest = obs[-1] if obs else None
    previous = obs[-2] if len(obs) > 1 else None
    return {
        "id": spec.id, "label": spec.label, "unit": spec.unit, "frequency": spec.frequency, "role": spec.role,
        "note": spec.note or None, "relevance": RELEVANCE.get(spec.id), "max_age_days": spec.max_age_days,
        "state": data.state, "reason": data.reason, "source": data.source or None, "source_url": data.source_url,
        "fetched_at": _when(data.fetched_at),
        "latest": {"period": latest.period, "value": latest.value} if latest else None,
        "previous": {"period": previous.period, "value": previous.value} if previous else None,
        "change": round(latest.value - previous.value, 6) if latest and previous else None,
        "history": [{"period": o.period, "value": o.value} for o in obs[-HISTORY_SHOWN:]],
        "skipped_values": data.skipped,
    }


def _event_item(event: CalendarEvent, now: datetime) -> dict:
    surprise = None
    if event.actual is not None and event.forecast is not None:
        surprise = "above" if event.actual > event.forecast else "below" if event.actual < event.forecast else "in_line"
    return {
        "name": event.name, "category": event.category, "release_time": iso(event.release_time),
        "impact": event.impact, "actual": event.actual, "forecast": event.forecast, "previous": event.previous,
        "unit": event.unit, "country": event.country or None,
        "released": event.release_time <= now, "surprise": surprise,
        "relevance": CATEGORY_RELEVANCE.get(event.category),
    }


def _calendar_block(calendar: CalendarData) -> dict:
    return {
        "state": calendar.state, "reason": calendar.reason, "source": calendar.source or None,
        "data_timestamp": _when(calendar.data_timestamp), "covers_until": _when(calendar.covers_until),
        "rejected_total": len(calendar.rejected),
        "rejected": [{"line": n, "reason": why} for n, why in calendar.rejected[:REJECTED_SHOWN]],
    }


def _bias_item(bias: MacroBias) -> dict:
    return {
        "bias": bias.bias, "score": bias.score, "voting": bias.voting, "caveat": bias.caveat,
        "families": [{"family": f.family, "label": f.label, "vote": f.vote, "weight": f.weight,
                      "reason": f.reason, "factors": list(f.factors)} for f in bias.families],
        "factors": [{"id": f.id, "family": f.family, "direction": f.direction, "title": f.title,
                     "explanation": f.explanation,
                     "points": [{"label": p.label, "period": p.period, "value": p.value, "unit": p.unit,
                                 "source": p.source or None} for p in f.points]} for f in bias.factors],
    }


def _restriction_item(r: Restriction) -> dict:
    return {
        "state": r.state, "reason": r.reason, "checked_at": iso(r.checked_at),
        "window": {"before_minutes": r.before_minutes, "after_minutes": r.after_minutes, "impacts": list(r.impacts)},
        "active": [{"name": e.name, "release_time": iso(e.release_time), "impact": e.impact} for e in r.active],
        "restricted_until": _when(r.restricted_until),
        "next_event": ({"name": r.next_event.name, "release_time": iso(r.next_event.release_time),
                        "impact": r.next_event.impact} if r.next_event else None),
        "covers_until": _when(r.covers_until),
    }


@router.get("/series")
async def series(core: Core = Depends(get_core)) -> dict:
    snap = await run_in_threadpool(core.macro.snapshot)
    return {
        "provider": _provider(core),
        "series": [_series_item(spec, snap.series[spec.id]) for spec in SERIES],
        "not_provided": [{"id": tid, "title": title, "reason": why} for tid, title, why in MISSING_TOPICS],
        "attempted_at": iso(snap.attempted_at),
    }


@router.get("/calendar")
async def calendar(days_back: int = Query(default=7, ge=0, le=60), days_ahead: int = Query(default=14, ge=0, le=60),
                   core: Core = Depends(get_core)) -> dict:
    data = await run_in_threadpool(core.macro.calendar)
    now = core.clock()
    lo, hi = now - timedelta(days=days_back), now + timedelta(days=days_ahead)
    shown: List[dict] = [_event_item(e, now) for e in data.events if lo <= e.release_time <= hi]
    return {"calendar": _calendar_block(data), "events": shown, "window": {"from": iso(lo), "to": iso(hi)},
            "total_events": len(data.events)}


@router.get("/bias")
async def bias(core: Core = Depends(get_core)) -> dict:
    result = await run_in_threadpool(core.macro.bias)
    cal = await run_in_threadpool(core.macro.calendar)
    now = core.clock()
    upcoming = core.macro.upcoming(72)
    return {
        "provider": _provider(core), **_bias_item(result),
        "upcoming_events": {
            "hours": 72, "impacts": list(core.macro.restriction_config.impacts), "calendar_state": cal.state,
            "events": [_event_item(e, now) for e in upcoming],
        },
        "computed_at": iso(now),
    }


@router.get("/restriction")
async def restriction(core: Core = Depends(get_core)) -> dict:
    return _restriction_item(await run_in_threadpool(core.macro.restriction))
