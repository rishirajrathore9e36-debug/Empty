"""GTv1 request and reply signing. The bridge (terminal/mt5-bridge/gt_bridge.py) carries the same
four functions; tests/test_signing.py proves the two copies produce identical bytes."""
from __future__ import annotations

import hashlib
import hmac
from typing import Optional

PROTOCOL = "GTv1"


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
