"""The backend and the bridge each carry their own copy of the signing code. They must agree byte for byte."""
import hashlib
import hmac

from fakemt5 import load_bridge
from goldterm.marketdata import signing

KEY = b"k" * 40


def test_both_copies_produce_identical_bytes_and_signatures():
    bridge = load_bridge()
    for method, target, ts, nonce, body in [
        ("GET", "/v1/health", 1796198400, "a" * 32, b""),
        ("get", "/v1/candles?count=5&name=XAUUSD-VIP&timeframe=M1", 1, "0f" * 16, b""),
        ("GET", "/v1/tick?name=A%23B", 1796198400, "ab" * 8, b"body"),
    ]:
        assert signing.request_message(method, target, ts, nonce, body) == bridge.request_message(method, target, ts, nonce, body)
        message = signing.request_message(method, target, ts, nonce, body)
        assert signing.sign(KEY, message) == bridge.sign(KEY, message)
    assert signing.response_message("ab" * 8, 5, 200, b"{}") == bridge.response_message("ab" * 8, 5, 200, b"{}")
    assert signing.PROTOCOL == bridge.PROTOCOL


def test_the_signature_is_the_documented_construction():
    message = "\n".join(["GTv1", "GET", "/v1/health", "100", "ab" * 8, hashlib.sha256(b"").hexdigest()]).encode()
    expected = hmac.new(KEY, message, hashlib.sha256).hexdigest()
    assert signing.sign(KEY, signing.request_message("GET", "/v1/health", 100, "ab" * 8)) == expected
    reply = "\n".join(["GTv1-resp", "ab" * 8, "100", "200", hashlib.sha256(b"{}").hexdigest()]).encode()
    assert signing.response_message("ab" * 8, 100, 200, b"{}") == reply


def test_every_signed_part_matters():
    base = signing.sign(KEY, signing.request_message("GET", "/v1/tick?name=X", 100, "ab" * 8))
    variants = [("GET", "/v1/tick?name=Y", 100, "ab" * 8), ("GET", "/v1/tick?name=X", 101, "ab" * 8),
                ("GET", "/v1/tick?name=X", 100, "cd" * 8), ("POST", "/v1/tick?name=X", 100, "ab" * 8)]
    for args in variants:
        assert signing.sign(KEY, signing.request_message(*args)) != base
    assert signing.sign(KEY, signing.request_message("GET", "/v1/tick?name=X", 100, "ab" * 8, b"x")) != base
    assert signing.sign(b"j" * 40, signing.request_message("GET", "/v1/tick?name=X", 100, "ab" * 8)) != base


def test_reply_signature_binds_status_body_and_nonce():
    base = signing.sign(KEY, signing.response_message("ab" * 8, 100, 200, b'{"a":1}'))
    for args in [("cd" * 8, 100, 200, b'{"a":1}'), ("ab" * 8, 100, 503, b'{"a":1}'), ("ab" * 8, 100, 200, b'{"a":2}')]:
        assert signing.sign(KEY, signing.response_message(*args)) != base


def test_verification_never_raises_on_garbage():
    message = signing.request_message("GET", "/x", 1, "ab" * 8)
    good = signing.sign(KEY, message)
    assert signing.signature_ok(KEY, message, good)
    for bad in [None, "", "zz", good[:-1], good + "0", "é中" * 10, good.upper()]:
        assert not signing.signature_ok(KEY, message, bad)
