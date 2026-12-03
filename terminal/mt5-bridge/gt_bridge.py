#!/usr/bin/env python3
"""Gold Terminal MT5 bridge, version 0.1.0.  READ ONLY.

Runs on the Windows computer that has MetaTrader 5 installed and logged in. The Gold Terminal
backend (for example on a Mac) asks it for ticks, candles, the symbol specification and the
account snapshot over your local network.

What this file does NOT do, by construction:
  * it contains no order, trade or modify code. The MetaTrader5 functions that send or check
    orders are never called and a test greps this file to keep it that way;
  * it never asks for, stores or logs an MT5 login or password: it uses the account the terminal
    is already logged in with;
  * it answers GET requests only, signed with a shared secret (protocol GTv1), and refuses
    everything else.

Everything it returns is what MT5 returned. A value MT5 did not give is null, never a guess.
All times are broker SERVER time exactly as MT5 reports them (MT5 encodes server time as if it
were UTC). Correcting that is the backend's job. The one true UTC value here is bridge_epoch_ms,
this computer's own clock, so keep Windows time synchronised.

Standard library only, plus the MetaTrader5 package (pip install MetaTrader5).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import socket
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlsplit

BRIDGE_VERSION = "0.1.0"
PROTOCOL = "GTv1"
KEY_ENV = "GT_BRIDGE_READ_KEY"
MIN_KEY_LENGTH = 32
MAX_SKEW_SECONDS = 30
MAX_BARS = 5000
TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
CANDLE_FIELDS = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
SYMBOL_RE = re.compile(r"^[A-Za-z0-9._#@-]{1,32}$")
NONCE_RE = re.compile(r"^[0-9a-f]{16,64}$")
TIMESTAMP_RE = re.compile(r"^[0-9]{9,11}$")
POSITION_TYPES = {0: "buy", 1: "sell"}
ORDER_TYPES = {0: "buy", 1: "sell", 2: "buy_limit", 3: "sell_limit", 4: "buy_stop", 5: "sell_stop",
               6: "buy_stop_limit", 7: "sell_stop_limit", 8: "close_by"}


# ---------------------------------------------------------------------------------- signing
# The backend (goldterm/marketdata/signing.py) has the same four functions. A test in the
# backend suite proves the two copies agree byte for byte.
def body_digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def request_message(method: str, target: str, ts: int, nonce: str, body: bytes = b"") -> bytes:
    return "\n".join((PROTOCOL, method.upper(), target, str(ts), nonce, body_digest(body))).encode("utf-8")


def response_message(nonce: str, ts: int, status: int, body: bytes) -> bytes:
    return "\n".join((PROTOCOL + "-resp", nonce, str(ts), str(status), body_digest(body))).encode("utf-8")


def sign(key: bytes, message: bytes) -> str:
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def signature_ok(key: bytes, message: bytes, signature: Optional[str]) -> bool:
    expected = sign(key, message).encode("ascii")
    return hmac.compare_digest(expected, (signature or "").encode("utf-8", "replace"))


# ---------------------------------------------------------------------------------- number hygiene
def _f(value) -> Optional[float]:
    """A finite float, or None. NaN and infinity never leave this file."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _i(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _s(value) -> Optional[str]:
    return value if isinstance(value, str) else None


def _mask_login(login) -> Optional[str]:
    text = str(login) if login is not None else ""
    return ("****" + text[-4:]) if text else None


# ---------------------------------------------------------------------------------- errors
class Mt5Unavailable(Exception):
    """MT5 cannot be reached or is not connected to the broker."""


class NoData(Exception):
    """MT5 is up but returned nothing for this request."""


class BadRequest(Exception):
    pass


class Denied(Exception):
    """A signed, well-formed request for something this bridge is not allowed to serve."""


class NotFound(Exception):
    pass


# ---------------------------------------------------------------------------------- MT5 session
class Mt5Link:
    """Owns the MetaTrader5 session: initialise it, notice when it dropped, initialise again.

    No credentials are ever passed: initialize() attaches to the terminal that is already logged in."""

    RETRY_SECONDS = 2.0

    def __init__(self, mt5, path: Optional[str] = None, monotonic: Callable[[], float] = time.monotonic) -> None:
        self.mt5 = mt5
        self.path = path
        self._monotonic = monotonic
        self._last_attempt: Optional[float] = None
        self._last_error = "MT5 has not been initialised yet"

    def error_text(self) -> str:
        try:
            code, text = self.mt5.last_error()
            return "%s %s" % (code, text)
        except Exception:
            return "unknown error"

    def _info(self):
        try:
            return self.mt5.terminal_info()
        except Exception:
            return None

    def _initialize(self) -> None:
        now = self._monotonic()
        if self._last_attempt is not None and now - self._last_attempt < self.RETRY_SECONDS:
            raise Mt5Unavailable(self._last_error)
        self._last_attempt = now
        try:
            ok = self.mt5.initialize(self.path) if self.path else self.mt5.initialize()
        except Exception as exc:
            ok = False
            self._last_error = "initialize() raised " + type(exc).__name__
        else:
            if not ok:
                self._last_error = "initialize() failed: " + self.error_text()
        if not ok:
            raise Mt5Unavailable(self._last_error)

    def ensure(self):
        """The terminal info, or Mt5Unavailable. Re-initialises when the session was lost."""
        info = self._info()
        if info is None:
            self._initialize()
            info = self._info()
            if info is None:
                raise Mt5Unavailable("terminal_info() returned nothing after initialize()")
        if not getattr(info, "connected", False):
            raise Mt5Unavailable("MT5 is running but is not connected to the broker server")
        return info

    def shutdown(self) -> None:
        try:
            self.mt5.shutdown()
        except Exception:
            pass


class NonceCache:
    """Remembers request nonces for a while so a captured request cannot be replayed."""

    def __init__(self, ttl: float, clock: Callable[[], float], max_entries: int = 50000) -> None:
        self.ttl = ttl
        self.clock = clock
        self.max_entries = max_entries
        self._seen: Dict[str, float] = {}

    def seen_or_add(self, nonce: str) -> bool:
        now = self.clock()
        if len(self._seen) >= self.max_entries // 2:
            self._seen = {n: t for n, t in self._seen.items() if t > now}
        if nonce in self._seen and self._seen[nonce] > now:
            return True
        self._seen[nonce] = now + self.ttl
        return False


def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    value = headers.get(name)
    if value is not None:
        return value
    wanted = name.lower()
    for key in headers.keys():
        if key.lower() == wanted:
            return headers.get(key)
    return None


# ---------------------------------------------------------------------------------- the application
class BridgeApp:
    def __init__(self, mt5, key: bytes, symbols: Sequence[str], allow_ips: Sequence[str] = (),
                 mt5_path: Optional[str] = None, clock: Callable[[], float] = time.time,
                 monotonic: Callable[[], float] = time.monotonic,
                 log: Optional[Callable[[str], None]] = None) -> None:
        if len(key) < MIN_KEY_LENGTH:
            raise ValueError("the shared key must be at least %d characters" % MIN_KEY_LENGTH)
        symbols = [s.strip() for s in symbols if s.strip()]
        if not symbols:
            raise ValueError("at least one symbol must be allowed (--symbols)")
        for name in symbols:
            if not SYMBOL_RE.match(name):
                raise ValueError("bad symbol name %r" % name)
        self.mt5 = mt5
        self.key = key
        self.symbols = tuple(dict.fromkeys(symbols))
        self.networks = [ipaddress.ip_network(item.strip(), strict=False) for item in allow_ips if item.strip()]
        self.clock = clock
        self.link = Mt5Link(mt5, mt5_path, monotonic)
        self.nonces = NonceCache(ttl=2 * MAX_SKEW_SECONDS + 5, clock=clock)
        self.log = log or (lambda text: print(text, file=sys.stderr, flush=True))

    # ---- replies
    def _unsigned(self, status: int, code: str, message: str, extra: Optional[dict] = None):
        body = {"code": code, "error": message}
        if extra:
            body.update(extra)
        raw = json.dumps(body, separators=(",", ":"), allow_nan=False, sort_keys=True).encode("utf-8")
        headers = {"Allow": "GET"} if status == 405 else {}
        return status, headers, raw

    def _signed(self, nonce: str, status: int, obj: dict):
        obj["bridge_epoch_ms"] = int(self.clock() * 1000)
        raw = json.dumps(obj, separators=(",", ":"), allow_nan=False, sort_keys=True).encode("utf-8")
        ts = int(self.clock())
        headers = {"X-GT-Timestamp": str(ts), "X-GT-Nonce": nonce,
                   "X-GT-Signature": sign(self.key, response_message(nonce, ts, status, raw))}
        return status, headers, raw

    def _ip_allowed(self, peer_ip: str) -> bool:
        if not self.networks:
            return True
        try:
            address = ipaddress.ip_address(peer_ip)
        except ValueError:
            return False
        return any(address in network for network in self.networks)

    # ---- the one entry point
    def handle(self, method: str, target: str, headers: Mapping[str, str], peer_ip: str):
        """Returns (status, headers, body). Order of checks: method, source address, signature,
        clock skew, replay, then the request itself."""
        if method != "GET":
            return self._unsigned(405, "method_not_allowed", "this bridge answers GET only")
        if not self._ip_allowed(peer_ip):
            return self._unsigned(403, "ip_denied", "source address is not allowed")
        ts_raw = _header(headers, "X-GT-Timestamp")
        nonce = _header(headers, "X-GT-Nonce")
        signature = _header(headers, "X-GT-Signature")
        if not (ts_raw and TIMESTAMP_RE.match(ts_raw) and nonce and NONCE_RE.match(nonce) and signature):
            return self._unsigned(401, "auth", "missing or malformed authentication headers")
        ts = int(ts_raw)
        if not signature_ok(self.key, request_message(method, target, ts, nonce), signature):
            return self._unsigned(401, "auth", "bad signature")
        skew = abs(self.clock() - ts)
        if skew > MAX_SKEW_SECONDS:
            return self._unsigned(401, "skew", "request timestamp is %d s away from this computer's clock "
                                  "(limit %d s): synchronise both clocks" % (skew, MAX_SKEW_SECONDS),
                                  {"bridge_epoch_ms": int(self.clock() * 1000)})
        if self.nonces.seen_or_add(nonce):
            return self._unsigned(401, "replay", "this request was already seen")
        try:
            status, obj = self._route(urlsplit(target))
        except BadRequest as exc:
            status, obj = 400, {"code": "bad_request", "error": str(exc)}
        except Denied as exc:
            status, obj = 403, {"code": "symbol_denied", "error": str(exc)}
        except NotFound as exc:
            status, obj = 404, {"code": "not_found", "error": str(exc)}
        except Mt5Unavailable as exc:
            status, obj = 503, {"code": "mt5_unavailable", "error": str(exc)}
        except NoData as exc:
            status, obj = 503, {"code": "no_data", "error": str(exc)}
        except Exception as exc:
            self.log(traceback.format_exc())
            status, obj = 500, {"code": "internal", "error": "internal error (%s)" % type(exc).__name__}
        return self._signed(nonce, status, obj)

    # ---- routing
    def _route(self, url) -> Tuple[int, dict]:
        routes = {
            "/v1/health": (self.r_health, ()),
            "/v1/symbol": (self.r_symbol, ("name",)),
            "/v1/tick": (self.r_tick, ("name",)),
            "/v1/candles": (self.r_candles, ("name", "timeframe", "count")),
            "/v1/account": (self.r_account, ()),
            "/v1/positions": (self.r_positions, ()),
            "/v1/orders": (self.r_orders, ()),
        }
        if url.path not in routes:
            raise NotFound("unknown endpoint")
        handler, allowed = routes[url.path]
        params: Dict[str, str] = {}
        for name, values in parse_qs(url.query, keep_blank_values=True).items():
            if name not in allowed:
                raise BadRequest("unknown parameter %r" % name)
            if len(values) != 1:
                raise BadRequest("parameter %r given more than once" % name)
            params[name] = values[0]
        return 200, handler(params)

    def _symbol_name(self, params: Mapping[str, str]) -> str:
        name = params.get("name", "")
        if not SYMBOL_RE.match(name):
            raise BadRequest("parameter 'name' is missing or not a valid symbol name")
        if name not in self.symbols:
            raise Denied("symbol %r is not in this bridge's allowed list" % name)
        return name

    def _symbol_info(self, name: str):
        """The symbol's info, making it visible in Market Watch only when it is not already."""
        info = self.mt5.symbol_info(name)
        if info is None:
            raise NotFound("symbol %r is not known to the broker (%s)" % (name, self.link.error_text()))
        if not getattr(info, "visible", True):
            self.mt5.symbol_select(name, True)
            info = self.mt5.symbol_info(name) or info
        return info

    # ---- endpoints
    def r_health(self, params) -> dict:
        mt5 = {"connected": False, "detail": None}
        account = None
        try:
            info = self.link.ensure()
            mt5 = {"connected": True, "detail": None, "build": _i(getattr(info, "build", None)),
                   "company": _s(getattr(info, "company", None)),
                   "trade_allowed": bool(getattr(info, "trade_allowed", False))}
            account = self._account_summary()
        except Mt5Unavailable as exc:
            mt5["detail"] = str(exc)
        return {"ok": True, "protocol": PROTOCOL, "bridge_version": BRIDGE_VERSION, "read_only": True,
                "symbols_allowed": list(self.symbols), "mt5": mt5, "account": account}

    def _account_kind(self, trade_mode) -> str:
        mode = _i(trade_mode)
        demo = getattr(self.mt5, "ACCOUNT_TRADE_MODE_DEMO", 0)
        real = getattr(self.mt5, "ACCOUNT_TRADE_MODE_REAL", 2)
        return "demo" if mode == demo else "real" if mode == real else "unknown"

    def _account_summary(self) -> Optional[dict]:
        info = self.mt5.account_info()
        if info is None:
            return None
        return {"kind": self._account_kind(getattr(info, "trade_mode", None)),
                "server": _s(getattr(info, "server", None)),
                "login_masked": _mask_login(getattr(info, "login", None)),
                "currency": _s(getattr(info, "currency", None))}

    def r_account(self, params) -> dict:
        self.link.ensure()
        info = self.mt5.account_info()
        if info is None:
            raise NoData("account_info() returned nothing: " + self.link.error_text())
        summary = self._account_summary() or {}
        summary.update({
            "leverage": _i(getattr(info, "leverage", None)),
            "balance": _f(getattr(info, "balance", None)),
            "equity": _f(getattr(info, "equity", None)),
            "profit": _f(getattr(info, "profit", None)),
            "margin": _f(getattr(info, "margin", None)),
            "margin_free": _f(getattr(info, "margin_free", None)),
            "margin_level": _f(getattr(info, "margin_level", None)),
            "credit": _f(getattr(info, "credit", None)),
            "trade_allowed": bool(getattr(info, "trade_allowed", False)),
        })
        return summary

    _SYMBOL_FLOATS = ("point", "trade_tick_size", "trade_tick_value", "trade_tick_value_profit",
                      "trade_tick_value_loss", "trade_contract_size", "volume_min", "volume_max",
                      "volume_step", "volume_limit", "swap_long", "swap_short", "margin_initial",
                      "margin_maintenance")
    _SYMBOL_INTS = ("digits", "spread", "trade_stops_level", "trade_freeze_level", "trade_mode",
                    "trade_calc_mode", "trade_exemode", "swap_mode", "filling_mode", "order_mode",
                    "expiration_mode")

    def r_symbol(self, params) -> dict:
        name = self._symbol_name(params)
        self.link.ensure()
        info = self._symbol_info(name)
        out = {"symbol": name, "description": _s(getattr(info, "description", None)),
               "currency_base": _s(getattr(info, "currency_base", None)),
               "currency_profit": _s(getattr(info, "currency_profit", None)),
               "currency_margin": _s(getattr(info, "currency_margin", None)),
               "spread_float": bool(getattr(info, "spread_float", False)),
               "visible": bool(getattr(info, "visible", False))}
        for field in self._SYMBOL_INTS:
            out[field] = _i(getattr(info, field, None))
        for field in self._SYMBOL_FLOATS:
            out[field] = _f(getattr(info, field, None))
        return out

    def r_tick(self, params) -> dict:
        name = self._symbol_name(params)
        self.link.ensure()
        self._symbol_info(name)
        tick = self.mt5.symbol_info_tick(name)
        if tick is None:
            raise NoData("no tick available for %s: %s" % (name, self.link.error_text()))
        seconds = _i(getattr(tick, "time", None))
        msc = _i(getattr(tick, "time_msc", None))
        if msc is not None and msc <= 0:
            msc = None
        return {"symbol": name, "time": seconds, "time_msc": msc,
                "bid": _f(getattr(tick, "bid", None)), "ask": _f(getattr(tick, "ask", None)),
                "last": _f(getattr(tick, "last", None)), "volume": _i(getattr(tick, "volume", None)),
                "flags": _i(getattr(tick, "flags", None))}

    def r_candles(self, params) -> dict:
        name = self._symbol_name(params)
        timeframe = params.get("timeframe", "")
        if timeframe not in TIMEFRAMES:
            raise BadRequest("timeframe must be one of %s" % ", ".join(TIMEFRAMES))
        raw_count = params.get("count", "")
        if not re.fullmatch(r"[0-9]{1,5}", raw_count) or not 1 <= int(raw_count) <= MAX_BARS:
            raise BadRequest("count must be a whole number from 1 to %d" % MAX_BARS)
        constant = getattr(self.mt5, "TIMEFRAME_" + timeframe, None)
        if constant is None:
            raise BadRequest("this MetaTrader5 package has no constant for %s" % timeframe)
        self.link.ensure()
        self._symbol_info(name)
        rates = self.mt5.copy_rates_from_pos(name, constant, 0, int(raw_count))
        if rates is None or len(rates) == 0:
            raise NoData("MT5 returned no candles for %s %s (the history may still be downloading, "
                         "retry shortly): %s" % (name, timeframe, self.link.error_text()))
        bars: List[list] = []
        invalid = 0
        for row in rates:
            values = [_i(row["time"]), _f(row["open"]), _f(row["high"]), _f(row["low"]), _f(row["close"]),
                      _i(row["tick_volume"]), _i(row["spread"]), _i(row["real_volume"])]
            if any(v is None for v in values[:5]):
                invalid += 1
                continue
            bars.append(values)
        tick = self.mt5.symbol_info_tick(name)
        latest = _i(getattr(tick, "time", None)) if tick is not None else None
        return {"symbol": name, "timeframe": timeframe, "fields": CANDLE_FIELDS, "bars": bars,
                "invalid_bars": invalid, "latest_tick_time": latest}

    def _filtered(self, rows) -> list:
        return [row for row in rows if getattr(row, "symbol", None) in self.symbols]

    def _rows(self, fetch, what: str):
        """positions_get / orders_get return None on error and an empty tuple when there are none.
        Some terminals return None for 'none'; MT5 then reports success (code 1) in last_error()."""
        self.link.ensure()
        rows = fetch()
        if rows is None:
            try:
                code = self.mt5.last_error()[0]
            except Exception:
                code = None
            if code != 1:
                raise NoData("%s() failed: %s" % (what, self.link.error_text()))
            rows = ()
        return self._filtered(rows)

    def r_positions(self, params) -> dict:
        rows = self._rows(self.mt5.positions_get, "positions_get")
        items = [{"ticket": _i(r.ticket), "symbol": r.symbol,
                  "type": POSITION_TYPES.get(_i(getattr(r, "type", None)), "unknown"),
                  "volume": _f(getattr(r, "volume", None)), "price_open": _f(getattr(r, "price_open", None)),
                  "sl": _f(getattr(r, "sl", None)), "tp": _f(getattr(r, "tp", None)),
                  "price_current": _f(getattr(r, "price_current", None)), "swap": _f(getattr(r, "swap", None)),
                  "profit": _f(getattr(r, "profit", None)), "magic": _i(getattr(r, "magic", None)),
                  "time_server": _i(getattr(r, "time", None))} for r in rows]
        return {"positions": items}

    def r_orders(self, params) -> dict:
        rows = self._rows(self.mt5.orders_get, "orders_get")
        items = []
        for r in rows:
            kind = _i(getattr(r, "type", None))
            items.append({"ticket": _i(r.ticket), "symbol": r.symbol,
                          "type": ORDER_TYPES.get(kind, "type_%s" % kind),
                          "volume_initial": _f(getattr(r, "volume_initial", None)),
                          "volume_current": _f(getattr(r, "volume_current", None)),
                          "price_open": _f(getattr(r, "price_open", None)),
                          "sl": _f(getattr(r, "sl", None)), "tp": _f(getattr(r, "tp", None)),
                          "magic": _i(getattr(r, "magic", None)),
                          "time_setup_server": _i(getattr(r, "time_setup", None))})
        return {"orders": items}


# ---------------------------------------------------------------------------------- HTTP layer
class BridgeServer(HTTPServer):
    """HTTPServer without the slow reverse-DNS lookup, and without Windows port sharing."""

    allow_reuse_address = os.name != "nt"
    app: BridgeApp

    def server_bind(self) -> None:
        if self.allow_reuse_address:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name = self.server_address[0]
        self.server_port = self.server_address[1]


class Handler(BaseHTTPRequestHandler):
    server_version = "gt-bridge/" + BRIDGE_VERSION
    sys_version = ""
    protocol_version = "HTTP/1.0"  # one request per connection: the MT5 API is not thread-safe
    timeout = 10

    def log_message(self, format, *args):  # noqa: A002
        self.server.app.log("%s %s" % (self.client_address[0], format % args))

    def _serve(self):
        app = self.server.app
        try:
            status, headers, body = app.handle(self.command, self.path, self.headers, self.client_address[0])
        except Exception:
            app.log(traceback.format_exc())
            status, headers, body = 500, {}, b'{"code":"internal","error":"internal error"}'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _serve


def make_server(app: BridgeApp, host: str, port: int) -> BridgeServer:
    server = BridgeServer((host, port), Handler)
    server.app = app
    return server


# ---------------------------------------------------------------------------------- command line
def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _fail(message: str) -> int:
    print("gt_bridge: " + message, file=sys.stderr)
    return 2


def _load_mt5():
    try:
        import MetaTrader5 as mt5  # type: ignore
    except ImportError:
        return None
    return mt5


def run_check(mt5, symbols: Sequence[str], mt5_path: Optional[str], out=print,
              clock: Callable[[], float] = time.time) -> int:
    """Prints what MT5 returns for each allowed symbol, then returns 0 (all fine) or 1."""
    link = Mt5Link(mt5, mt5_path)
    out("Gold Terminal bridge check (read only, nothing is sent to the broker)")
    try:
        info = link.ensure()
    except Mt5Unavailable as exc:
        out("MT5: NOT AVAILABLE: %s" % exc)
        return 1
    out("MT5 terminal : connected=%s build=%s company=%s" % (
        getattr(info, "connected", None), getattr(info, "build", None), getattr(info, "company", None)))
    app = BridgeApp(mt5, b"x" * MIN_KEY_LENGTH, symbols, mt5_path=mt5_path, clock=clock, log=lambda t: None)
    account = app._account_summary()
    out("Account      : %s" % (account if account else "account_info() returned nothing"))
    problems = 0
    for name in app.symbols:
        out("Symbol %s" % name)
        try:
            spec = app.r_symbol({"name": name})
            out("  spec  : digits=%s contract_size=%s volume_min=%s volume_step=%s tick_size=%s tick_value=%s"
                % (spec["digits"], spec["trade_contract_size"], spec["volume_min"], spec["volume_step"],
                   spec["trade_tick_size"], spec["trade_tick_value"]))
            tick = app.r_tick({"name": name})
            shown = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(tick["time"])) if tick["time"] else "none"
            out("  tick  : bid=%s ask=%s time as MT5 stores it=%s" % (tick["bid"], tick["ask"], shown))
            if tick["time"]:
                diff = tick["time"] - clock()
                out("  clock : MT5 tick time minus this computer's UTC clock = %+d s (about %+.1f h)."
                    % (round(diff), diff / 3600.0))
                out("          If the market is open this is the broker's offset from UTC; if the market is "
                    "closed it is meaningless.")
            bars = app.r_candles({"name": name, "timeframe": "M1", "count": "3"})
            out("  M1    : %d bars, newest open time as MT5 stores it=%s" % (
                len(bars["bars"]), time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(bars["bars"][-1][0]))
                if bars["bars"] else "none"))
        except (Mt5Unavailable, NoData, NotFound, BadRequest, Denied) as exc:
            problems += 1
            out("  PROBLEM: %s" % exc)
    out("RESULT: %s" % ("OK" if problems == 0 else "%d problem(s)" % problems))
    return 0 if problems == 0 else 1


def main(argv: Optional[Sequence[str]] = None, mt5_module=None) -> int:
    parser = argparse.ArgumentParser(prog="gt_bridge.py", description="Gold Terminal MT5 bridge (read only).")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--symbols", required=True,
                        help="comma separated broker symbol names this bridge may serve, for example XAUUSD-VIP")
    parser.add_argument("--allow-ip", action="append", default=[],
                        help="only accept connections from this address or network (repeatable). "
                             "Required when --host is not a loopback address")
    parser.add_argument("--mt5-path", default=None, help="full path to terminal64.exe if MT5 is not found")
    parser.add_argument("--check", action="store_true", help="print what MT5 returns, then exit")
    args = parser.parse_args(argv)

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    allow_ips = [part.strip() for item in args.allow_ip for part in item.split(",") if part.strip()]
    mt5 = mt5_module or _load_mt5()
    if mt5 is None:
        return _fail("the MetaTrader5 package is not installed: run  pip install MetaTrader5  "
                     "(Windows only, Python 3.12 to 3.14)")
    if not symbols or not all(SYMBOL_RE.match(s) for s in symbols):
        return _fail("--symbols needs valid broker symbol names, for example XAUUSD-VIP")
    if args.check:
        try:
            return run_check(mt5, symbols, args.mt5_path)
        finally:
            Mt5Link(mt5).shutdown()
    key = (os.environ.get(KEY_ENV) or "").strip()
    if len(key) < MIN_KEY_LENGTH:
        return _fail("set the environment variable %s to a secret of at least %d characters "
                     "(see README.md for how to generate one)" % (KEY_ENV, MIN_KEY_LENGTH))
    if not 1 <= args.port <= 65535:
        return _fail("--port must be between 1 and 65535")
    if not _is_loopback(args.host):
        try:
            ipaddress.ip_address(args.host)
        except ValueError:
            return _fail("--host must be an IP address (for example 0.0.0.0), got %r" % args.host)
        if not allow_ips:
            return _fail("refusing to listen on %s without --allow-ip: name the one computer that may "
                         "connect, for example --allow-ip 192.168.1.20" % args.host)
    try:
        app = BridgeApp(mt5, key.encode("utf-8"), symbols, allow_ips, args.mt5_path)
        server = make_server(app, args.host, args.port)
    except (ValueError, OSError) as exc:
        return _fail(str(exc))
    print("Gold Terminal MT5 bridge %s: READ ONLY. Listening on http://%s:%d for symbols %s%s"
          % (BRIDGE_VERSION, args.host, server.server_port, ", ".join(app.symbols),
             ("; accepting only " + ", ".join(allow_ips)) if allow_ips else ""), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopping", flush=True)
    finally:
        server.server_close()
        app.link.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
