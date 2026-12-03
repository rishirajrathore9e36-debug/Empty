"""The market data service: one place that talks to the bridge, learns the broker's clock,
classifies tick freshness, stores completed candles and reports honest state.

Rules it keeps:
  * no value is ever generated: no bridge, no data; a bad reply is dropped, not repaired;
  * candles are stored only when the broker's offset from UTC has been MEASURED recently, and each
    row records the offset it used and whether that was observed or assumed (see db.models.Candle);
  * a candle is stored only once the broker's own clock has passed its end;
  * events are published on real transitions only, never on every poll."""
from __future__ import annotations

import logging
import math
import threading
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from ..config import Settings
from ..db.models import Candle, SystemState
from ..events.bus import EventBus
from ..timeutil import iso, utcnow
from .client import BridgeClient
from .errors import (BridgeBadResponse, BridgeError, BridgeHTTPError, MarketDataError, NoData, NotConfigured,
                     OffsetUnknown)
from .freshness import CLOCK_ERROR, DELAYED, FRESH, STALE, UNKNOWN, classify
from .servertime import (MAX_OFFSET_SECONDS, MIN_OFFSET_SECONDS, SNAP_SECONDS, OffsetChange, ServerClock,
                         snap_offset)

log = logging.getLogger("goldterm.marketdata")

SOURCE = "marketdata"
PROTOCOL = "GTv1"
STATE_KEY = "marketdata.server_offset"
OFFSET_RECENT_SECONDS = 600.0
AUTO_REFRESH_BARS = 120
TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}
CANDLE_FIELDS = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]


def next_delay(base: float, failures: int, cap: float = 30.0) -> float:
    """Seconds to wait before the next poll: the normal interval, doubling after each failure up to a cap."""
    if failures <= 0:
        return base
    return min(base * (2 ** min(failures, 20)), max(base, cap))


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _utc_label(offset_seconds: int) -> str:
    return "UTC%+.1f h" % (offset_seconds / 3600.0)


def _utc(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, timezone.utc)


class MarketDataService:
    def __init__(self, settings: Settings, session_factory: sessionmaker, bus: EventBus,
                 client: Optional[BridgeClient] = None, clock: Callable[[], datetime] = utcnow) -> None:
        self._s = settings
        self._sf = session_factory
        self._bus = bus
        self._clock = clock
        self._client = client
        if self._client is None and settings.bridge_url and settings.bridge_key:
            self._client = BridgeClient(settings.bridge_url, settings.bridge_key, settings.bridge_timeout_seconds)
        self._lock = threading.RLock()
        offset, valid_from = self._load_offset()
        self._servertime = ServerClock(offset, valid_from)
        self._conn_state: Optional[str] = None
        self._conn_reason: Optional[str] = None
        self._conn_detail: Optional[str] = None
        self._fresh_state: Optional[str] = None
        self._last_attempt: Optional[datetime] = None
        self._confirmed_at: Optional[datetime] = None
        self._health: Optional[dict] = None
        self._last_tick: Optional[dict] = None
        self._synced: set = set()
        self._last_candle_sync: Optional[datetime] = None

    @property
    def configured(self) -> bool:
        return self._client is not None

    # ------------------------------------------------------------------ plumbing
    def _emit(self, type_: str, message: str, level: str, data: dict) -> None:
        try:
            self._bus.publish(SOURCE, type_, message, level, data)
        except Exception:
            log.exception("could not publish %s", type_)

    def _touch(self) -> None:
        with self._lock:
            self._last_attempt = self._clock()

    def _set_connection(self, state: str, reason: Optional[str], detail: Optional[str]) -> None:
        with self._lock:
            changed = state != self._conn_state
            self._conn_state, self._conn_reason, self._conn_detail = state, reason, detail
            account = (self._health or {}).get("account") or {}
        if not changed:
            return
        if state == "connected":
            self._emit("marketdata.connected", "Connected to the MT5 bridge", "info",
                       {"symbol": self._s.symbol, "account_kind": account.get("kind"), "server": account.get("server")})
        else:
            self._emit("marketdata.disconnected", "Lost the MT5 bridge: %s" % (detail or reason), "warning",
                       {"reason": reason, "detail": detail})

    def _call(self, path: str, **params) -> dict:
        if self._client is None:
            raise NotConfigured("no MT5 bridge is configured (set GT_BRIDGE_URL and GT_BRIDGE_READ_KEY)")
        try:
            reply = self._client.get(path, **params)
            epoch = reply.get("bridge_epoch_ms")
            if not _is_int(epoch) or epoch <= 0:
                raise BridgeBadResponse("the reply carries no valid bridge_epoch_ms")
        except BridgeHTTPError:
            raise  # the bridge answered properly; it just had nothing for this request
        except BridgeError as exc:
            self._set_connection("disconnected", exc.state, exc.detail)
            raise
        finally:
            self._touch()  # every attempt counts, successful or not: silence is what "unavailable" means
        if path != "/v1/health":  # health decides for itself, from what MT5 reports
            self._set_connection("connected", None, None)
        return reply

    # ------------------------------------------------------------------ persisted offset
    def _load_offset(self) -> Tuple[Optional[int], Optional[int]]:
        try:
            with self._sf() as session:
                row = session.get(SystemState, STATE_KEY)
                value = None if row is None else row.value
        except Exception:
            log.exception("could not read the persisted server offset")
            return None, None
        if not isinstance(value, dict):
            return None, None
        offset, valid_from = value.get("offset_seconds"), value.get("valid_from_server")
        if not _is_int(offset) or offset % SNAP_SECONDS or not MIN_OFFSET_SECONDS <= offset <= MAX_OFFSET_SECONDS:
            return None, None
        return offset, valid_from if _is_int(valid_from) else None

    def _offset_changed(self, change: OffsetChange) -> None:
        now = self._clock()
        value = {"offset_seconds": change.current, "valid_from_server": change.valid_from_server,
                 "confirmed_at": iso(now)}
        first = change.previous is None
        message = ("Measured the broker's server time: %s" % _utc_label(change.current)) if first else \
            "Broker server time changed from %s to %s" % (_utc_label(change.previous), _utc_label(change.current))
        try:
            with self._sf.begin() as session:
                row = session.get(SystemState, STATE_KEY)
                if row is None:
                    session.add(SystemState(key=STATE_KEY, value=value, updated_at=now))
                else:
                    row.value, row.updated_at = value, now
                self._bus.stage(session, SOURCE, "marketdata.server_offset_changed", message,
                                "info" if first else "warning",
                                {"previous_seconds": change.previous, "offset_seconds": change.current,
                                 "valid_from_server_time": change.valid_from_server})
            self._bus.dispatch()
        except Exception:
            log.exception("could not persist the server offset")

    # ------------------------------------------------------------------ bridge reads
    def refresh_health(self) -> dict:
        reply = self._call("/v1/health")
        mt5 = reply.get("mt5")
        if reply.get("protocol") != PROTOCOL or not isinstance(mt5, dict):
            exc = BridgeBadResponse("unexpected reply from /v1/health")
            self._set_connection("disconnected", exc.state, exc.detail)
            raise exc
        account = reply.get("account") if isinstance(reply.get("account"), dict) else None
        allowed = reply.get("symbols_allowed") if isinstance(reply.get("symbols_allowed"), list) else None
        health = {"bridge_version": reply.get("bridge_version"), "read_only": reply.get("read_only") is True,
                  "symbols_allowed": allowed, "symbol_allowed": (self._s.symbol in allowed) if allowed else None,
                  "mt5": mt5, "account": account}
        with self._lock:
            self._health = health
        if mt5.get("connected") is True:
            self._set_connection("connected", None, None)
        else:
            self._set_connection("disconnected", "mt5_unavailable", str(mt5.get("detail") or "MT5 is not connected"))
        return health

    def _parse_tick(self, reply: dict) -> dict:
        bid, ask, seconds, msc = reply.get("bid"), reply.get("ask"), reply.get("time"), reply.get("time_msc")
        if reply.get("symbol") != self._s.symbol:
            raise BridgeBadResponse("the tick is for %r, not %r" % (reply.get("symbol"), self._s.symbol))
        if not (_is_num(bid) and _is_num(ask) and bid > 0 and ask > 0):
            raise NoData("the bridge returned a tick without a usable bid and ask")
        if ask < bid:
            raise BridgeBadResponse("crossed market (ask %s below bid %s): tick refused" % (ask, bid))
        if not _is_int(seconds) or seconds <= 0:
            raise BridgeBadResponse("the tick has no valid time")
        if msc is not None and not (_is_int(msc) and abs(msc // 1000 - seconds) <= 1):
            raise BridgeBadResponse("the tick's millisecond time disagrees with its second time")
        last = reply.get("last")
        return {"bid": float(bid), "ask": float(ask), "last": float(last) if _is_num(last) else None,
                "time": seconds, "time_msc": msc if msc is not None else seconds * 1000,
                "bridge_epoch_ms": reply["bridge_epoch_ms"]}

    def fetch_tick(self) -> dict:
        reply = self._call("/v1/tick", name=self._s.symbol)
        return self._ingest_tick(self._parse_tick(reply))

    def _ingest_tick(self, tick: dict) -> dict:
        with self._lock:
            change = self._servertime.observe(tick["time_msc"], tick["bridge_epoch_ms"])
            offset, source = self._servertime.offset, self._servertime.source
            if self._servertime.last_confirm_ms == tick["bridge_epoch_ms"]:
                self._confirmed_at = self._clock()
        if change is not None:
            self._offset_changed(change)
        bridge_now = tick["bridge_epoch_ms"] / 1000.0
        if offset is None:
            utc_epoch, age = None, None
        else:
            utc_epoch = tick["time_msc"] / 1000.0 - offset
            age = bridge_now - utc_epoch
        freshness = classify(age, self._s.tick_fresh_seconds, self._s.tick_stale_seconds)
        out = {"symbol": self._s.symbol, "bid": tick["bid"], "ask": tick["ask"], "last": tick["last"],
               "spread": round(tick["ask"] - tick["bid"], 8), "time_server": tick["time"],
               "time_utc": iso(_utc(utc_epoch)) if utc_epoch is not None else None,
               "age_seconds": round(age, 3) if age is not None else None, "freshness": freshness,
               "usable": freshness == FRESH, "offset_seconds": offset, "offset_source": source,
               "bridge_time_utc": iso(_utc(bridge_now))}
        with self._lock:
            self._last_tick = dict(out, utc_epoch=utc_epoch)
        self._on_freshness(freshness, age)
        return out

    def _on_freshness(self, freshness: str, age: Optional[float]) -> None:
        coarse = "ok" if freshness == FRESH else "bad" if freshness in (STALE, CLOCK_ERROR) else None
        if coarse is None:
            return
        with self._lock:
            previous, self._fresh_state = self._fresh_state, coarse
        if coarse == previous:
            return
        if coarse == "ok":
            self._emit("marketdata.tick_fresh", "Receiving fresh ticks" if previous is None else "Ticks are fresh again",
                       "info", {"age_seconds": age})
        else:
            self._emit("marketdata.tick_stale", "The latest tick is %s" % freshness.replace("_", " "), "warning",
                       {"freshness": freshness, "age_seconds": age})

    def fetch_symbol(self) -> dict:
        reply = self._call("/v1/symbol", name=self._s.symbol)
        if reply.get("symbol") != self._s.symbol:
            raise BridgeBadResponse("the symbol reply is for %r" % (reply.get("symbol"),))
        return reply

    def fetch_account(self) -> dict:
        return self._call("/v1/account")

    # ------------------------------------------------------------------ reporting
    def _last_known(self) -> Optional[dict]:
        with self._lock:
            tick = self._last_tick
        if tick is None:
            return None
        age = None if tick["utc_epoch"] is None else self._clock().timestamp() - tick["utc_epoch"]
        return {"bid": tick["bid"], "ask": tick["ask"], "time_utc": tick["time_utc"],
                "age_seconds": round(age, 1) if age is not None else None,
                "freshness": classify(age, self._s.tick_fresh_seconds, self._s.tick_stale_seconds),
                "offset_source": tick["offset_source"], "age_basis": "backend_clock"}

    def status(self) -> dict:
        """Current state. Never raises. Asks the bridge once; when it cannot, says so and shows the
        last tick it ever received, flagged with its age."""
        if self._client is None:
            return {"state": "not_configured", "symbol": self._s.symbol,
                    "detail": "No MT5 bridge is configured (set GT_BRIDGE_URL and GT_BRIDGE_READ_KEY). "
                              "No price, account or candle data is available.",
                    "bridge": None, "account": None, "server_time": None, "last_known_tick": None}
        try:
            self.refresh_health()
        except MarketDataError:
            pass
        with self._lock:
            state, reason, detail = self._conn_state, self._conn_reason, self._conn_detail
            health = self._health
            clock = self._servertime
            confirmed_at = self._confirmed_at
            server_time = {"offset_seconds": clock.offset, "source": clock.source,
                           "valid_from_server_time": clock.valid_from_server,
                           "confirmed_recently": confirmed_at is not None and
                           (self._clock() - confirmed_at).total_seconds() <= OFFSET_RECENT_SECONDS}
        return {"state": state or "unknown", "reason": reason, "detail": detail, "symbol": self._s.symbol,
                "bridge": None if health is None else {k: health[k] for k in
                                                       ("bridge_version", "read_only", "symbols_allowed",
                                                        "symbol_allowed", "mt5")},
                "account": None if health is None else health["account"],
                "server_time": server_time, "last_known_tick": self._last_known()}

    def components(self) -> Tuple[dict, dict]:
        """(broker, market_data) for /api/health. No network access: reports what the last contact showed."""
        if self._client is None:
            return ({"status": "not_configured",
                     "detail": "No MT5 bridge is configured (set GT_BRIDGE_URL and GT_BRIDGE_READ_KEY). "
                               "No account, position or order data is available."},
                    {"status": "not_configured",
                     "detail": "No market data source is configured. No price is shown or estimated."})
        with self._lock:
            attempt, state, reason, detail = self._last_attempt, self._conn_state, self._conn_reason, self._conn_detail
            tick, health = self._last_tick, self._health
        poll = self._s.market_poll_seconds
        window = max(self._s.tick_stale_seconds, 3 * poll)
        if attempt is None or (self._clock() - attempt).total_seconds() > window:
            why = "the MT5 bridge has not been asked recently" + (" (the market data poller is switched off)" if poll == 0 else "")
            return {"status": "unavailable", "detail": why}, {"status": "unavailable", "detail": why}
        if state != "connected":
            return ({"status": "disconnected", "detail": detail or reason or "the MT5 bridge is not reachable",
                     "reason": reason},
                    {"status": "unavailable", "detail": "no live data while the broker connection is down"})
        account = (health or {}).get("account") or {}
        broker = {"status": "ok", "detail": "MT5 bridge reachable and MT5 connected to the broker",
                  "account_kind": account.get("kind"), "server": account.get("server")}
        if tick is None:
            return broker, {"status": "unavailable", "detail": "no tick received yet"}
        freshness = tick["freshness"]
        status = {FRESH: "ok", DELAYED: "delayed", STALE: "stale", CLOCK_ERROR: "clock_error"}.get(freshness, "unavailable")
        notes = {"ok": "ticks are fresh", "delayed": "ticks are delayed", "stale": "the newest tick is stale",
                 "clock_error": "the newest tick is dated in the future: clock problem",
                 "unavailable": "the broker's server-time offset is not measured yet, so tick age is unknown"}
        return broker, {"status": status, "detail": notes[status], "freshness": freshness,
                        "tick_age_seconds": tick["age_seconds"], "offset_source": tick["offset_source"]}

    # ------------------------------------------------------------------ candles
    def sync_candles(self, timeframe: str, count: int, announce: bool = True) -> dict:
        if timeframe not in TIMEFRAME_SECONDS:
            raise ValueError("unknown timeframe %r" % (timeframe,))
        if not 1 <= count <= 5000:
            raise ValueError("count must be between 1 and 5000")
        if self._client is None:
            raise NotConfigured("no MT5 bridge is configured (set GT_BRIDGE_URL and GT_BRIDGE_READ_KEY)")
        with self._lock:
            if self._servertime.observed is None:
                raise OffsetUnknown("the broker's server-time offset has not been confirmed by live ticks in this "
                                    "run yet, so candle times cannot be corrected; candles are not stored")
        reply = self._call("/v1/candles", name=self._s.symbol, timeframe=timeframe, count=count)
        bars, latest = self._parse_bars(reply, timeframe)
        with self._lock:
            age = self._servertime.confirm_age_seconds(reply["bridge_epoch_ms"])
            offset, valid_from = self._servertime.observed, self._servertime.valid_from_server
        if age is None or age > OFFSET_RECENT_SECONDS or offset is None:
            raise OffsetUnknown("the broker's server-time offset was last confirmed %s ago (limit %d s): wait for "
                                "live ticks, candles are not stored" % ("never" if age is None else "%d s" % age,
                                                                         OFFSET_RECENT_SECONDS))
        # Cross-check inside this very reply: if the newest tick says the broker's clock is no longer at the
        # offset we measured, a change is under way. Storing now would misplace the newest bars by hours.
        fresh_reading = snap_offset(latest - reply["bridge_epoch_ms"] / 1000.0)
        if fresh_reading is not None and fresh_reading != offset:
            raise OffsetUnknown("the newest tick suggests the broker's clock is now UTC%+.1f h, not the measured "
                                "UTC%+.1f h: waiting for confirmation, candles are not stored"
                                % (fresh_reading / 3600.0, offset / 3600.0))
        step = TIMEFRAME_SECONDS[timeframe]
        keep, forming, misaligned, invalid = [], 0, 0, 0
        for t, o, h, l, c, tv, sp, rv in bars:
            if t + step > latest:
                forming += 1
            elif t % step:
                misaligned += 1
            elif not (o > 0 and l > 0 and l <= min(o, c) <= max(o, c) <= h):
                invalid += 1
            else:
                keep.append((t, o, h, l, c, tv, sp, rv))
        summary = self._store(timeframe, keep, offset, valid_from)
        summary.update({"symbol": self._s.symbol, "timeframe": timeframe, "requested": count, "received": len(bars),
                        "dropped_still_forming": forming, "dropped_misaligned": misaligned,
                        "dropped_invalid": invalid, "bridge_invalid_bars": reply["invalid_bars"],
                        "offset_seconds": offset})
        if announce:
            self._emit("marketdata.candles_synced", "Stored %d new %s candles" % (summary["stored_new"], timeframe),
                       "info", summary)
        return summary

    def _parse_bars(self, reply: dict, timeframe: str) -> Tuple[List[tuple], int]:
        if (reply.get("symbol") != self._s.symbol or reply.get("timeframe") != timeframe
                or reply.get("fields") != CANDLE_FIELDS or not isinstance(reply.get("bars"), list)
                or not _is_int(reply.get("invalid_bars"))):
            raise BridgeBadResponse("unexpected shape of the candles reply")
        latest = reply.get("latest_tick_time")
        if latest is None:
            raise NoData("the bridge gave no latest tick time, so it is unknown which candle is still forming")
        if not _is_int(latest) or latest <= 0:
            raise BridgeBadResponse("bad latest_tick_time in the candles reply")
        bars, previous = [], 0
        for raw in reply["bars"]:
            if not (isinstance(raw, list) and len(raw) == 8 and _is_int(raw[0]) and raw[0] > previous
                    and all(_is_num(v) for v in raw[1:5])
                    and all(v is None or _is_int(v) for v in raw[5:])):
                raise BridgeBadResponse("a candle in the reply is malformed or out of order")
            previous = raw[0]
            bars.append((raw[0], float(raw[1]), float(raw[2]), float(raw[3]), float(raw[4]), raw[5], raw[6], raw[7]))
        return bars, latest

    def _store(self, timeframe: str, bars: List[tuple], offset: int, valid_from: Optional[int]) -> dict:
        summary = {"stored_new": 0, "updated": 0, "unchanged": 0, "assumed_offset": 0, "newest_candle_utc": None}
        if not bars:
            return summary
        now = self._clock()
        with self._sf.begin() as session:
            existing = {row.server_time: row for row in session.scalars(
                select(Candle).where(Candle.symbol == self._s.symbol, Candle.timeframe == timeframe,
                                     Candle.server_time >= bars[0][0], Candle.server_time <= bars[-1][0]))}
            for t, o, h, l, c, tv, sp, rv in bars:
                basis = "observed" if valid_from is not None and t >= valid_from else "assumed"
                row = existing.get(t)
                if row is None:
                    session.add(Candle(symbol=self._s.symbol, timeframe=timeframe, server_time=t,
                                       open_time=_utc(t - offset), offset_seconds=offset, offset_basis=basis,
                                       open=o, high=h, low=l, close=c, tick_volume=tv, spread=sp,
                                       real_volume=rv, fetched_at=now))
                    summary["stored_new"] += 1
                    summary["assumed_offset"] += basis == "assumed"
                    continue
                changed = (row.open, row.high, row.low, row.close, row.tick_volume, row.spread, row.real_volume) \
                    != (o, h, l, c, tv, sp, rv)
                if changed:
                    row.open, row.high, row.low, row.close = o, h, l, c
                    row.tick_volume, row.spread, row.real_volume, row.fetched_at = tv, sp, rv, now
                # a stored row's time and offset are never rewritten: they were right when it was stored
                summary["updated" if changed else "unchanged"] += 1
            summary["newest_candle_utc"] = iso(_utc(bars[-1][0] - offset))
        return summary

    def read_candles(self, timeframe: str, limit: int) -> dict:
        if timeframe not in TIMEFRAME_SECONDS:
            raise ValueError("unknown timeframe %r" % (timeframe,))
        with self._sf() as session:
            rows = list(session.scalars(select(Candle).where(Candle.symbol == self._s.symbol,
                                                              Candle.timeframe == timeframe)
                                        .order_by(Candle.open_time.desc()).limit(limit)))
        rows.reverse()
        bars = [{"time": int(row.open_time.timestamp()), "open": row.open, "high": row.high, "low": row.low,
                 "close": row.close, "tick_volume": row.tick_volume, "spread": row.spread,
                 "offset_basis": row.offset_basis} for row in rows]
        return {"symbol": self._s.symbol, "timeframe": timeframe, "count": len(bars), "bars": bars,
                "assumed_offset_bars": sum(1 for b in bars if b["offset_basis"] == "assumed")}

    # ------------------------------------------------------------------ polling
    def run_cycle(self) -> dict:
        """One polling pass: health, then the tick, then (when due) candles. Never raises."""
        result: Dict[str, object] = {"ok": False}
        try:
            health = self.refresh_health()
            if health["mt5"].get("connected") is True:
                self.fetch_tick()
                result["ok"] = True
            else:
                result["error"] = "mt5_unavailable"
        except MarketDataError as exc:
            result["error"] = exc.state
        except Exception as exc:  # a bug must not kill the poller
            log.exception("market data cycle failed")
            result["error"] = type(exc).__name__
        if result["ok"] and self._auto_sync_due():
            self._auto_sync()
        return result

    def _auto_sync_due(self) -> bool:
        every = self._s.candle_sync_seconds
        if every <= 0 or not self._s.candle_timeframes:
            return False
        last = self._last_candle_sync
        return last is None or (self._clock() - last).total_seconds() >= every

    def _auto_sync(self) -> None:
        for timeframe in self._s.candle_timeframes:
            first = timeframe not in self._synced
            try:
                self.sync_candles(timeframe, self._s.candle_backfill if first else AUTO_REFRESH_BARS, announce=first)
                self._synced.add(timeframe)
            except OffsetUnknown:
                return  # try again next cycle, once live ticks have confirmed the offset
            except MarketDataError as exc:
                log.warning("candle sync %s skipped: %s", timeframe, exc.detail)
            except Exception:
                log.exception("candle sync %s failed", timeframe)
        self._last_candle_sync = self._clock()

