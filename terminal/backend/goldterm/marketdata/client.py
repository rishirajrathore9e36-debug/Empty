"""HTTP client for the MT5 bridge. Standard library only.

Every request is signed and every reply must be signed back with the same key, bound to this
request's nonce. An unsigned or wrongly signed reply is never used. Environment proxies are
ignored on purpose (the bridge is on the local network) and redirects are refused."""
from __future__ import annotations

import http.client
import json
import secrets
import time
import urllib.error
import urllib.request
from typing import Callable, Optional
from urllib.parse import urlencode, urlsplit

from .errors import BridgeAuthError, BridgeBadResponse, BridgeHTTPError, BridgeUnavailable, Mt5Down, NotConfigured
from .signing import request_message, response_message, sign, signature_ok

MIN_KEY_LENGTH = 32
MAX_RESPONSE_BYTES = 16 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class BridgeClient:
    def __init__(self, base_url: str, key: str, timeout: float = 5.0,
                 clock: Callable[[], float] = time.time) -> None:
        parts = urlsplit(base_url or "")
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/")
                or parts.query or parts.fragment or parts.username):
            raise NotConfigured("the bridge URL must look like http://192.168.1.10:8765")
        if len(key or "") < MIN_KEY_LENGTH:
            raise NotConfigured("the bridge key must be at least %d characters" % MIN_KEY_LENGTH)
        self._base = "%s://%s" % (parts.scheme, parts.netloc)
        self._key = key.encode("utf-8")
        self._timeout = timeout
        self._clock = clock
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    @property
    def base_url(self) -> str:
        return self._base

    def get(self, path: str, timeout: Optional[float] = None, **params) -> dict:
        target = path + (("?" + urlencode(sorted((k, str(v)) for k, v in params.items()))) if params else "")
        nonce = secrets.token_hex(16)
        ts = int(self._clock())
        headers = {"X-GT-Timestamp": str(ts), "X-GT-Nonce": nonce,
                   "X-GT-Signature": sign(self._key, request_message("GET", target, ts, nonce)),
                   "Accept": "application/json", "User-Agent": "goldterm-bridge-client"}
        request = urllib.request.Request(self._base + target, headers=headers, method="GET")
        try:
            with self._opener.open(request, timeout=timeout or self._timeout) as reply:
                status, reply_headers, raw = reply.status, reply.headers, reply.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            try:
                status, reply_headers, raw = exc.code, exc.headers, exc.read(MAX_RESPONSE_BYTES + 1)
            finally:
                exc.close()
        except (OSError, http.client.HTTPException) as exc:
            raise BridgeUnavailable("cannot reach the MT5 bridge at %s: %s" % (self._base, _why(exc))) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise BridgeBadResponse("the bridge reply is larger than %d bytes" % MAX_RESPONSE_BYTES)
        return self._interpret(status, reply_headers, raw, nonce)

    def _interpret(self, status: int, headers, raw: bytes, nonce: str) -> dict:
        signature = headers.get("X-GT-Signature")
        reply_ts = headers.get("X-GT-Timestamp")
        reply_nonce = headers.get("X-GT-Nonce")
        if signature and reply_ts and reply_nonce:
            if reply_nonce != nonce:
                raise BridgeBadResponse("the reply does not belong to this request (nonce mismatch)")
            try:
                ts = int(reply_ts)
            except ValueError:
                raise BridgeBadResponse("the reply timestamp is not a number") from None
            if not signature_ok(self._key, response_message(nonce, ts, status, raw), signature):
                raise BridgeBadResponse("the reply signature is wrong: forged, corrupted or a different key")
            body = _json_object(raw)
            if status == 200:
                return body
            code, message = body.get("code"), str(body.get("error") or "error from the bridge")
            if status == 503 and code == "mt5_unavailable":
                raise Mt5Down(message)
            raise BridgeHTTPError(status, code if isinstance(code, str) else None, message)
        if status in (401, 403):
            body = _json_object(raw, strict=False)
            message = str(body.get("error") or "the bridge refused the request")
            bridge_ms = body.get("bridge_epoch_ms")
            if isinstance(bridge_ms, int) and not isinstance(bridge_ms, bool):
                message += " (bridge clock is %+d s from this computer's)" % round(bridge_ms / 1000.0 - self._clock())
            raise BridgeAuthError(message)
        raise BridgeBadResponse("unsigned reply with HTTP status %d: not trusted" % status)


def _json_object(raw: bytes, strict: bool = True) -> dict:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        value = None
    if not isinstance(value, dict):
        if strict:
            raise BridgeBadResponse("the bridge reply is not a JSON object")
        return {}
    return value


def _why(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None)
    return str(reason if reason is not None else exc) or type(exc).__name__
