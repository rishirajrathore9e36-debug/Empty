"""The real gt_bridge.py and the real client, talking over real localhost HTTP, against the MT5 test double."""
import http.client
import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import goldterm.marketdata.client as client_module
from fakemt5 import BRIDGE_KEY, BRIDGE_PATH, FakeMT5, Order, Position, World, load_bridge
from goldterm.marketdata.client import BridgeClient
from goldterm.marketdata.errors import (BridgeAuthError, BridgeBadResponse, BridgeHTTPError, BridgeUnavailable,
                                        Mt5Down, NotConfigured)
from goldterm.marketdata.signing import request_message, response_message, sign

bridge = load_bridge()
KEY = BRIDGE_KEY.encode()
READ_ONLY_MT5_CALLS = {"initialize", "shutdown", "terminal_info", "account_info", "symbol_info", "symbol_select",
                       "symbol_info_tick", "copy_rates_from_pos", "positions_get", "orders_get"}


def make_app(fake, world, **kwargs):
    return bridge.BridgeApp(fake, KEY, kwargs.pop("symbols", [fake.symbol]), clock=world, monotonic=world,
                            log=lambda text: None, **kwargs)


def signed(target, ts, nonce=None, key=KEY, method="GET"):
    nonce = nonce or secrets.token_hex(16)
    return {"X-GT-Timestamp": str(ts), "X-GT-Nonce": nonce,
            "X-GT-Signature": sign(key, request_message(method, target, ts, nonce))}


def raw_get(app, world, target, **kwargs):
    return app.handle("GET", target, signed(target, int(world.now)), kwargs.get("peer", "127.0.0.1"))


@pytest.fixture
def http_bridge(fake, world):
    app = make_app(fake, world)
    server = bridge.make_server(app, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    yield app, "http://127.0.0.1:%d" % server.server_port
    server.shutdown()
    server.server_close()
    thread.join(3)


@pytest.fixture
def client(http_bridge, world):
    return BridgeClient(http_bridge[1], BRIDGE_KEY, timeout=3, clock=world)


# ------------------------------------------------------------------ what it serves
def test_health_reports_read_only_state_and_a_masked_account(client, fake):
    h = client.get("/v1/health")
    assert h["ok"] and h["read_only"] is True and h["protocol"] == "GTv1"
    assert h["mt5"]["connected"] is True and h["symbols_allowed"] == [fake.symbol]
    assert h["account"] == {"kind": "demo", "server": "VTMarkets-Demo", "login_masked": "****5678", "currency": "USD"}
    assert "12345678" not in json.dumps(h)


def test_tick_is_what_mt5_returned_in_broker_server_time(client, fake, world):
    t = client.get("/v1/tick", name=fake.symbol)
    assert (t["bid"], t["ask"], t["last"], t["symbol"]) == (3612.88, 3613.15, 0.0, fake.symbol)
    assert t["time"] == int(world.now - 0.4 + 7200)  # NOT corrected to UTC: that is the backend's job
    assert t["time_msc"] == int(round((world.now - 0.4 + 7200) * 1000))
    assert t["bridge_epoch_ms"] == int(world.now * 1000)


def test_symbol_specification_and_a_missing_field_is_null_not_invented(client, fake):
    s = client.get("/v1/symbol", name=fake.symbol)
    assert s["digits"] == 2 and s["trade_contract_size"] == 100.0 and s["volume_min"] == 0.01
    assert s["volume_step"] == 0.01 and s["trade_tick_size"] == 0.01 and s["currency_profit"] == "USD"
    assert s["volume_limit"] is None  # the test double has no such field: it must not be made up


def test_account_snapshot_never_carries_the_name_or_full_login(client):
    a = client.get("/v1/account")
    assert a["balance"] == 10000.0 and a["equity"] == 10012.5 and a["kind"] == "demo"
    assert "name" not in a and "12345678" not in json.dumps(a) and "Test Person" not in json.dumps(a)


@pytest.mark.parametrize("timeframe,step", [("M1", 60), ("M5", 300), ("M15", 900), ("M30", 1800), ("H1", 3600),
                                            ("H4", 14400), ("D1", 86400)])
def test_candles_for_every_timeframe(client, fake, timeframe, step):
    r = client.get("/v1/candles", name=fake.symbol, timeframe=timeframe, count=20)
    assert r["fields"] == ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
    times = [bar[0] for bar in r["bars"]]
    assert len(times) == 20 and times == sorted(set(times)) and all(t % step == 0 for t in times)
    assert r["latest_tick_time"] == client.get("/v1/tick", name=fake.symbol)["time"]
    assert r["invalid_bars"] == 0


def test_a_bar_with_nan_is_dropped_and_counted_and_the_reply_is_valid_json(client, fake):
    def poison(rows):
        t = rows[-1]
        return rows[:-1] + [(t[0], float("nan"), t[2], t[3], t[4], t[5], t[6], t[7])]
    fake.rates_mutator = poison
    r = client.get("/v1/candles", name=fake.symbol, timeframe="M1", count=10)
    assert r["invalid_bars"] == 1 and len(r["bars"]) == 9


def test_positions_and_orders_only_for_allowed_symbols(client, fake):
    fake.positions = [Position(11, 1796205000, 0, 0.1, 3600.0, 3590.0, 3620.0, 3612.0, -0.5, 12.0, 7, fake.symbol),
                      Position(12, 1796205000, 1, 1.0, 1.1, 0.0, 0.0, 1.1, 0.0, 0.0, 0, "EURUSD")]
    fake.orders = [Order(21, 1796205000, 2, 0.1, 0.1, 3500.0, 0.0, 0.0, 0, fake.symbol),
                   Order(22, 1796205000, 99, 0.1, 0.1, 3500.0, 0.0, 0.0, 0, fake.symbol),
                   Order(23, 1796205000, 4, 1.0, 1.0, 1.0, 0.0, 0.0, 0, "EURUSD")]
    p = client.get("/v1/positions")["positions"]
    assert [(x["ticket"], x["type"], x["volume"], x["time_server"]) for x in p] == [(11, "buy", 0.1, 1796205000)]
    o = client.get("/v1/orders")["orders"]
    assert [(x["ticket"], x["type"]) for x in o] == [(21, "buy_limit"), (22, "type_99")]


def test_no_positions_is_an_empty_list_but_a_failure_is_not(client, fake):
    assert client.get("/v1/positions") == {"positions": [], "bridge_epoch_ms": client.get("/v1/health")["bridge_epoch_ms"]}
    fake.positions_none_ok = True  # some terminals return None with last_error code 1 for "none"
    assert client.get("/v1/positions")["positions"] == []
    fake.fail_lists = True
    with pytest.raises(BridgeHTTPError) as err:
        client.get("/v1/positions")
    assert err.value.status == 503 and err.value.code == "no_data"


# ------------------------------------------------------------------ requests it refuses
def test_a_symbol_that_is_not_allowed_never_reaches_mt5(client, fake):
    before = list(fake.calls)
    with pytest.raises(BridgeHTTPError) as err:
        client.get("/v1/tick", name="EURUSD")
    assert err.value.status == 403 and err.value.code == "symbol_denied"
    assert "symbol_info_tick" not in fake.calls[len(before):] and "symbol_info" not in fake.calls[len(before):]


def test_an_unknown_symbol_is_a_404(client, fake):
    fake.symbol_known = False
    with pytest.raises(BridgeHTTPError) as err:
        client.get("/v1/symbol", name=fake.symbol)
    assert err.value.status == 404 and err.value.code == "not_found"


@pytest.mark.parametrize("params", [
    dict(timeframe="W1", count=5), dict(timeframe="M1", count=0), dict(timeframe="M1", count=5001),
    dict(timeframe="M1", count="abc"), dict(timeframe="M1", count="-1"), dict(timeframe="M1", count="1e3"),
    dict(timeframe="M1", count=""), dict(timeframe="M1"), dict(count=5), dict(timeframe="m1", count=5)])
def test_bad_candle_parameters_are_a_400(client, fake, params):
    with pytest.raises(BridgeHTTPError) as err:
        client.get("/v1/candles", name=fake.symbol, **params)
    assert err.value.status == 400 and err.value.code == "bad_request"


def test_the_largest_allowed_request_works(client, fake):
    assert len(client.get("/v1/candles", name=fake.symbol, timeframe="M1", count=5000)["bars"]) == 5000


def test_unknown_duplicate_and_invalid_symbol_parameters_are_refused(fake, world):
    app = make_app(fake, world)
    for target in ["/v1/tick?name=XAUUSD-VIP&extra=1", "/v1/tick?name=XAUUSD-VIP&name=XAUUSD-VIP",
                   "/v1/tick?name=bad%20name", "/v1/tick", "/v1/tick?name=" + "A" * 40]:
        status, _, _ = raw_get(app, world, target)
        assert status == 400, target
    assert raw_get(app, world, "/v1/nothing")[0] == 404
    assert raw_get(app, world, "/v1/health?x=1")[0] == 400


def test_no_data_from_mt5_is_a_503_no_data(client, fake):
    fake.rates_mutator = lambda rows: []
    with pytest.raises(BridgeHTTPError) as err:
        client.get("/v1/candles", name=fake.symbol, timeframe="M1", count=5)
    assert err.value.status == 503 and err.value.code == "no_data"
    fake.tick_available = False
    with pytest.raises(BridgeHTTPError) as err:
        client.get("/v1/tick", name=fake.symbol)
    assert err.value.code == "no_data"


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
def test_anything_but_get_is_refused_and_touches_nothing(http_bridge, fake, method):
    app, url = http_bridge
    before = list(fake.calls)
    conn = http.client.HTTPConnection(url.split("//")[1], timeout=3)
    conn.request(method, "/v1/tick?name=" + fake.symbol, body=b"{}" if method != "HEAD" else None)
    reply = conn.getresponse()
    reply.read()
    assert reply.status == 405 and reply.getheader("Allow") == "GET"
    conn.close()
    assert fake.calls == before


# ------------------------------------------------------------------ authentication
def test_a_wrong_key_is_refused(http_bridge, world):
    other = BridgeClient(http_bridge[1], "another-key-0123456789abcdefghijklmnop", timeout=3, clock=world)
    with pytest.raises(BridgeAuthError, match="bad signature"):
        other.get("/v1/health")


def test_missing_or_malformed_auth_headers_are_refused(fake, world):
    app = make_app(fake, world)
    ts = int(world.now)
    good = signed("/v1/health", ts)
    cases = [{}, {k: v for k, v in good.items() if k != "X-GT-Signature"}, dict(good, **{"X-GT-Nonce": "nothex!!"}),
             dict(good, **{"X-GT-Nonce": "ab" * 4}), dict(good, **{"X-GT-Timestamp": "yesterday"}),
             dict(good, **{"X-GT-Timestamp": "-5"})]
    for headers in cases:
        status, _, body = app.handle("GET", "/v1/health", headers, "127.0.0.1")
        assert status == 401 and json.loads(body)["code"] == "auth"


def test_a_signature_for_another_path_or_time_is_refused(fake, world):
    app = make_app(fake, world)
    ts = int(world.now)
    for headers, target in [(signed("/v1/health", ts), "/v1/account"),
                            (signed("/v1/tick?name=XAUUSD-VIP", ts), "/v1/tick?name=EURUSD")]:
        assert app.handle("GET", target, headers, "127.0.0.1")[0] == 401
    h = signed("/v1/health", ts)
    h["X-GT-Timestamp"] = str(ts + 1)
    assert app.handle("GET", "/v1/health", h, "127.0.0.1")[0] == 401


def test_a_captured_request_cannot_be_replayed(fake, world):
    app = make_app(fake, world)
    headers = signed("/v1/health", int(world.now))
    assert app.handle("GET", "/v1/health", headers, "127.0.0.1")[0] == 200
    status, _, body = app.handle("GET", "/v1/health", headers, "127.0.0.1")
    assert status == 401 and json.loads(body)["code"] == "replay"
    world.advance(200)  # long after the nonce memory expired the timestamp is too old anyway
    assert app.handle("GET", "/v1/health", headers, "127.0.0.1")[0] == 401


def test_clock_skew_is_refused_and_the_message_says_how_far_off(http_bridge, world):
    off = BridgeClient(http_bridge[1], BRIDGE_KEY, timeout=3, clock=lambda: world.now + 100)
    with pytest.raises(BridgeAuthError, match=r"clock is -100 s"):
        off.get("/v1/health")
    near = BridgeClient(http_bridge[1], BRIDGE_KEY, timeout=3, clock=lambda: world.now + 25)
    assert near.get("/v1/health")["ok"]


def test_nonce_memory_expires(world):
    cache = bridge.NonceCache(ttl=10, clock=world)
    assert cache.seen_or_add("a") is False and cache.seen_or_add("a") is True
    world.advance(11)
    assert cache.seen_or_add("a") is False


def test_source_address_allow_list(fake, world):
    one = make_app(fake, world, allow_ips=["10.9.8.7"])
    assert raw_get(one, world, "/v1/health", peer="127.0.0.1")[0] == 403
    assert raw_get(one, world, "/v1/health", peer="10.9.8.7")[0] == 200
    net = make_app(fake, world, allow_ips=["192.168.1.0/24"])
    assert raw_get(net, world, "/v1/health", peer="192.168.1.77")[0] == 200
    assert raw_get(net, world, "/v1/health", peer="192.168.2.1")[0] == 403
    assert raw_get(net, world, "/v1/health", peer="not an address")[0] == 403
    status, headers, body = raw_get(one, world, "/v1/health", peer="127.0.0.1")
    assert "X-GT-Signature" not in headers and json.loads(body)["code"] == "ip_denied"


def test_the_allow_list_is_enforced_over_real_http(fake, world, http_bridge):
    app, url = http_bridge
    app.networks = [bridge.ipaddress.ip_network("10.0.0.0/8")]
    with pytest.raises(BridgeAuthError, match="not allowed"):
        BridgeClient(url, BRIDGE_KEY, timeout=3, clock=world).get("/v1/health")


# ------------------------------------------------------------------ MT5 trouble
def test_mt5_not_running_then_recovering_without_a_restart(client, fake, world):
    fake.initialized, fake.init_ok = False, False
    h = client.get("/v1/health")
    assert h["mt5"]["connected"] is False and "initialize() failed" in h["mt5"]["detail"] and h["account"] is None
    with pytest.raises(Mt5Down):
        client.get("/v1/tick", name=fake.symbol)
    fake.init_ok = True
    world.advance(3)  # the bridge retries initialize() at most every 2 s
    assert client.get("/v1/tick", name=fake.symbol)["bid"] == 3612.88


def test_initialize_is_not_hammered(client, fake, world):
    fake.initialized, fake.init_ok = False, False
    for _ in range(5):
        with pytest.raises(Mt5Down):
            client.get("/v1/tick", name=fake.symbol)
    assert fake.calls.count("initialize") == 1
    world.advance(2.5)
    with pytest.raises(Mt5Down):
        client.get("/v1/tick", name=fake.symbol)
    assert fake.calls.count("initialize") == 2


def test_a_lost_mt5_session_is_reinitialised(client, fake):
    fake.initialized = False  # the terminal was closed and reopened
    assert client.get("/v1/tick", name=fake.symbol)["ask"] == 3613.15
    assert fake.calls.count("initialize") == 1


def test_mt5_running_but_disconnected_from_the_broker(client, fake):
    fake.connected = False
    assert client.get("/v1/health")["mt5"] == {"connected": False, "detail": "MT5 is running but is not connected to the broker server"}
    with pytest.raises(Mt5Down, match="not connected to the broker"):
        client.get("/v1/candles", name=fake.symbol, timeframe="M1", count=3)


def test_credentials_are_never_passed_to_mt5(fake, world):
    app = bridge.BridgeApp(fake, KEY, [fake.symbol], mt5_path="C:\\MT5\\terminal64.exe", clock=world, monotonic=world,
                           log=lambda t: None)
    fake.initialized = False
    raw_get(app, world, "/v1/health")
    assert fake.init_args == [(("C:\\MT5\\terminal64.exe",), {})]


def test_the_bridge_only_ever_calls_read_functions(client, fake):
    for path, params in [("/v1/health", {}), ("/v1/symbol", {"name": fake.symbol}), ("/v1/tick", {"name": fake.symbol}),
                         ("/v1/candles", {"name": fake.symbol, "timeframe": "H1", "count": 3}),
                         ("/v1/account", {}), ("/v1/positions", {}), ("/v1/orders", {})]:
        client.get(path, **params)
    assert set(fake.calls) <= READ_ONLY_MT5_CALLS
    assert not [name for name in dir(fake) if name.startswith("order_")]  # the double cannot even be asked to trade


def test_an_internal_error_is_a_500_without_details(fake, world):
    app = make_app(fake, world)
    fake.account_info = lambda: 1 / 0
    status, headers, body = raw_get(app, world, "/v1/account")
    assert status == 500 and json.loads(body)["code"] == "internal" and "division" not in body.decode()
    assert "X-GT-Signature" in headers


# ------------------------------------------------------------------ the client distrusts replies
class Evil:
    """A server whose replies the test controls."""

    def __init__(self):
        self.respond = None
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                outer.requests.append(self.headers.get("X-GT-Nonce"))
                status, headers, body = outer.respond(self)
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%d" % self.server.server_port

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)


def signed_reply(handler, status, body, key=KEY, nonce=None, ts=1796198400):
    nonce = nonce or handler.headers["X-GT-Nonce"]
    return status, {"X-GT-Timestamp": str(ts), "X-GT-Nonce": nonce,
                    "X-GT-Signature": sign(key, response_message(nonce, ts, status, body))}, body


@pytest.fixture
def evil():
    server = Evil()
    yield server
    server.close()


def evil_client(evil, world):
    return BridgeClient(evil.url, BRIDGE_KEY, timeout=3, clock=world)


GOOD = json.dumps({"ok": True, "bridge_epoch_ms": 1}).encode()


def test_sanity_a_correctly_signed_reply_is_accepted(evil, world):
    evil.respond = lambda h: signed_reply(h, 200, GOOD)
    assert evil_client(evil, world).get("/v1/health")["ok"] is True


@pytest.mark.parametrize("name,respond", [
    ("unsigned", lambda h: (200, {}, GOOD)),
    ("signed with another key", lambda h: signed_reply(h, 200, GOOD, key=b"x" * 40)),
    ("body changed after signing", lambda h: (lambda r: (r[0], r[1], GOOD.replace(b"true", b"fals")))(signed_reply(h, 200, GOOD))),
    ("status changed after signing", lambda h: (lambda r: (503, r[1], r[2]))(signed_reply(h, 200, GOOD))),
    ("reply to a different request", lambda h: signed_reply(h, 200, GOOD, nonce="ab" * 16)),
    ("signed but not JSON", lambda h: signed_reply(h, 200, b"<html>")),
    ("signed JSON array", lambda h: signed_reply(h, 200, b"[1,2]")),
    ("html error page", lambda h: (500, {}, b"<html>oops</html>")),
    ("redirect", lambda h: (302, {"Location": "/elsewhere"}, b"")),
    ("garbled timestamp", lambda h: (lambda r: (r[0], dict(r[1], **{"X-GT-Timestamp": "soon"}), r[2]))(signed_reply(h, 200, GOOD))),
])
def test_a_reply_that_is_not_authentic_is_never_used(evil, world, name, respond):
    evil.respond = respond
    with pytest.raises(BridgeBadResponse):
        evil_client(evil, world).get("/v1/health")
    assert len(evil.requests) == 1  # and redirects are not followed


def test_a_reply_captured_for_one_request_cannot_answer_another(evil, world):
    captured = []

    def respond(handler):
        if not captured:
            reply = signed_reply(handler, 200, GOOD)
            captured.append(reply)
            return reply
        return captured[0]  # the replayed answer to the first request
    evil.respond = respond
    c = evil_client(evil, world)
    assert c.get("/v1/health")["ok"]
    with pytest.raises(BridgeBadResponse, match="nonce"):
        c.get("/v1/health")


def test_unsigned_auth_refusals_and_signed_errors_are_told_apart(evil, world):
    c = evil_client(evil, world)
    evil.respond = lambda h: (401, {}, b'{"code":"auth","error":"bad signature"}')
    with pytest.raises(BridgeAuthError, match="bad signature"):
        c.get("/v1/health")
    evil.respond = lambda h: signed_reply(h, 403, b'{"code":"symbol_denied","error":"no","bridge_epoch_ms":1}')
    with pytest.raises(BridgeHTTPError) as err:
        c.get("/v1/health")
    assert (err.value.status, err.value.code) == (403, "symbol_denied")
    evil.respond = lambda h: signed_reply(h, 503, b'{"code":"mt5_unavailable","error":"MT5 down","bridge_epoch_ms":1}')
    with pytest.raises(Mt5Down, match="MT5 down"):
        c.get("/v1/health")


def test_an_oversized_reply_is_refused(evil, world, monkeypatch):
    monkeypatch.setattr(client_module, "MAX_RESPONSE_BYTES", 100)
    evil.respond = lambda h: signed_reply(h, 200, json.dumps({"pad": "x" * 500}).encode())
    with pytest.raises(BridgeBadResponse, match="larger"):
        evil_client(evil, world).get("/v1/health")


def test_environment_proxies_are_ignored(http_bridge, world, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    assert BridgeClient(http_bridge[1], BRIDGE_KEY, timeout=3, clock=world).get("/v1/health")["ok"]


def test_unreachable_and_silent_bridges_are_unavailable(world):
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()  # nothing listens here now
    with pytest.raises(BridgeUnavailable, match="cannot reach"):
        BridgeClient("http://127.0.0.1:%d" % port, BRIDGE_KEY, timeout=1, clock=world).get("/v1/health")
    silent = socket.socket()
    silent.bind(("127.0.0.1", 0))
    silent.listen(1)  # accepts the connection (kernel backlog) but never answers
    try:
        with pytest.raises(BridgeUnavailable):
            BridgeClient("http://127.0.0.1:%d" % silent.getsockname()[1], BRIDGE_KEY, timeout=0.3, clock=world).get("/v1/health")
    finally:
        silent.close()


@pytest.mark.parametrize("url,key", [("", BRIDGE_KEY), ("192.168.1.5:8765", BRIDGE_KEY), ("ftp://h:1", BRIDGE_KEY),
                                     ("http://h:1/path", BRIDGE_KEY), ("http://h:1?x=1", BRIDGE_KEY),
                                     ("http://user@h:1", BRIDGE_KEY), ("http://h:1", "short"), ("http://h:1", "")])
def test_client_refuses_bad_configuration(url, key):
    with pytest.raises(NotConfigured):
        BridgeClient(url, key)


def test_bridge_app_refuses_bad_configuration(fake, world):
    for kwargs in [dict(key=b"short", symbols=["X"]), dict(key=KEY, symbols=[]), dict(key=KEY, symbols=["bad name"]),
                   dict(key=KEY, symbols=["X"], allow_ips=["not-an-ip"])]:
        with pytest.raises(ValueError):
            bridge.BridgeApp(fake, kwargs.pop("key"), kwargs.pop("symbols"), **kwargs)


# ------------------------------------------------------------------ the command line
def test_check_prints_what_mt5_returns_without_secrets(fake, world):
    lines = []
    assert bridge.run_check(fake, [fake.symbol], None, out=lines.append, clock=world) == 0
    text = "\n".join(lines)
    assert "RESULT: OK" in text and "digits=2" in text and "bid=3612.88" in text and "+2.0 h" in text
    assert "12345678" not in text and "Test Person" not in text


def test_check_fails_clearly(fake, world):
    fake.connected = False
    lines = []
    assert bridge.run_check(fake, [fake.symbol], None, out=lines.append, clock=world) == 1 and "NOT AVAILABLE" in lines[-1]
    fake.connected, fake.symbol_known = True, False
    lines = []
    assert bridge.run_check(fake, [fake.symbol], None, out=lines.append, clock=world) == 1
    assert any("PROBLEM" in line for line in lines) and lines[-1].startswith("RESULT: 1 problem")


def never_serve(monkeypatch):
    """A refusal test must fail fast, not hang, if the refusal ever stops working."""
    def boom(*args, **kwargs):
        raise AssertionError("the bridge tried to start serving when it should have refused")
    monkeypatch.setattr(bridge, "make_server", boom)


def test_main_refuses_unsafe_or_incomplete_startup(fake, monkeypatch, capsys):
    never_serve(monkeypatch)
    monkeypatch.delenv("GT_BRIDGE_READ_KEY", raising=False)
    assert bridge.main(["--symbols", "XAUUSD-VIP"], mt5_module=fake) == 2
    assert "GT_BRIDGE_READ_KEY" in capsys.readouterr().err
    monkeypatch.setenv("GT_BRIDGE_READ_KEY", "too-short")
    assert bridge.main(["--symbols", "XAUUSD-VIP"], mt5_module=fake) == 2
    monkeypatch.setenv("GT_BRIDGE_READ_KEY", BRIDGE_KEY)
    assert bridge.main(["--symbols", "XAUUSD-VIP", "--host", "0.0.0.0"], mt5_module=fake) == 2
    assert "--allow-ip" in capsys.readouterr().err
    assert bridge.main(["--symbols", "XAUUSD-VIP", "--host", "my-laptop", "--allow-ip", "1.2.3.4"], mt5_module=fake) == 2
    assert bridge.main(["--symbols", "bad name"], mt5_module=fake) == 2
    assert bridge.main(["--symbols", "XAUUSD-VIP", "--port", "70000"], mt5_module=fake) == 2
    assert bridge.main(["--symbols", "XAUUSD-VIP", "--allow-ip", "garbage"], mt5_module=fake) == 2
    monkeypatch.setattr(bridge, "_load_mt5", lambda: None)
    assert bridge.main(["--symbols", "XAUUSD-VIP"]) == 2 and "pip install MetaTrader5" in capsys.readouterr().err


def test_main_check_mode_needs_no_key(fake, monkeypatch, capsys):
    monkeypatch.delenv("GT_BRIDGE_READ_KEY", raising=False)
    assert bridge.main(["--symbols", fake.symbol, "--check"], mt5_module=fake) == 0
    assert "RESULT: OK" in capsys.readouterr().out


def test_the_key_is_never_printed(fake, monkeypatch, capsys):
    never_serve(monkeypatch)
    monkeypatch.setenv("GT_BRIDGE_READ_KEY", BRIDGE_KEY)
    bridge.main(["--symbols", "XAUUSD-VIP", "--host", "0.0.0.0"], mt5_module=fake)
    out = capsys.readouterr()
    assert BRIDGE_KEY not in out.out + out.err


# ------------------------------------------------------------------ the file itself
def test_the_bridge_source_contains_no_trading_code_and_no_credentials():
    source = BRIDGE_PATH.read_text(encoding="utf-8")
    for banned in ["order_send", "order_check", "order_calc", "positions_close", "history_deals", "history_orders",
                   "login=", "password=", "shutil", "subprocess", "os.system", "eval(", "exec("]:
        assert banned not in source, banned
    assert source.isascii()
    assert "def do_GET" in source or "do_GET = " in source
    assert not any(line.strip().startswith("def do_P") for line in source.splitlines())


def test_nothing_in_the_product_imports_the_test_double():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "goldterm"
    assert not [p for p in root.rglob("*.py") if "fakemt5" in p.read_text(encoding="utf-8")]
