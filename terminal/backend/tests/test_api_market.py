"""The HTTP surface of the market data layer, health integration and the background poller."""
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from fakemt5 import FakeMT5, InProcessClient, feed
from goldterm.app import create_app
from goldterm.marketdata.errors import BridgeUnavailable
from helpers import ADMIN, HEADERS, all_keys

BANNED = {"bid", "ask", "price", "last", "balance", "equity", "margin", "profit"}


@pytest.fixture
def api(market_settings, world, market_client):
    with TestClient(create_app(market_settings, clock=world.utc, market_client=market_client)) as c:
        yield c


@pytest.fixture
def bare(settings, clock):
    with TestClient(create_app(settings, clock=clock)) as c:
        yield c


def wait_for(predicate, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def tick_in_server(api, world, n=3):
    for _ in range(n):
        world.advance(1)
        assert api.get("/api/market/tick").status_code == 200


# ------------------------------------------------------------------ not configured
def test_unconfigured_endpoints_say_not_configured(bare):
    s = bare.get("/api/market/status")
    assert s.status_code == 200 and s.json()["state"] == "not_configured" and s.json()["last_known_tick"] is None
    for path in ("/api/market/tick", "/api/market/symbol"):
        r = bare.get(path)
        assert r.status_code == 503 and r.json()["state"] == "not_configured" and "GT_BRIDGE_URL" in r.json()["detail"]
    assert bare.get("/api/market/account", headers=HEADERS).status_code == 503
    assert bare.get("/api/market/candles").json() == {"symbol": "XAUUSD", "timeframe": "M1", "count": 0, "bars": [],
                                                      "assumed_offset_bars": 0}
    h = bare.get("/api/health").json()
    assert h["broker"]["status"] == h["market_data"]["status"] == "not_configured"
    assert not all_keys(h) & BANNED


# ------------------------------------------------------------------ prices
def test_status_tick_and_symbol_carry_real_values(api, world):
    tick_in_server(api, world)
    t = api.get("/api/market/tick").json()
    assert (t["bid"], t["ask"], t["freshness"], t["usable"], t["offset_source"]) == (3612.88, 3613.15, "fresh", True, "observed")
    s = api.get("/api/market/status").json()
    assert s["state"] == "connected" and s["account"]["kind"] == "demo" and s["bridge"]["read_only"] is True
    assert s["bridge"]["symbol_allowed"] is True and s["server_time"]["offset_seconds"] == 7200
    sym = api.get("/api/market/symbol").json()
    assert sym["symbol"] == "XAUUSD-VIP" and sym["trade_contract_size"] == 100.0 and sym["volume_step"] == 0.01


def test_the_account_snapshot_needs_the_admin_token(api):
    assert api.get("/api/market/account").status_code == 401
    assert api.get("/api/market/account", headers={"X-Admin-Token": "wrong-token-0123456789"}).status_code == 401
    a = api.get("/api/market/account", headers=HEADERS).json()
    assert a["balance"] == 10000.0 and a["kind"] == "demo" and a["login_masked"] == "****5678"
    assert "name" not in a and "12345678" not in str(a)


def test_a_lost_bridge_is_a_503_with_a_state_not_a_price(api, market_client, world):
    tick_in_server(api, world)
    market_client.fail = BridgeUnavailable("cannot reach the MT5 bridge: connection refused")
    r = api.get("/api/market/tick")
    assert r.status_code == 503 and r.json()["state"] == "bridge_unreachable" and not all_keys(r.json()) & BANNED
    s = api.get("/api/market/status")
    assert s.status_code == 200 and s.json()["state"] == "disconnected"
    assert s.json()["last_known_tick"]["freshness"] in ("fresh", "delayed", "stale")  # flagged, with its age
    h = api.get("/api/health").json()
    assert h["broker"]["status"] == "disconnected" and h["market_data"]["status"] == "unavailable"
    assert h["trading_ready"]["ready"] is False and "broker: disconnected" in h["trading_ready"]["blockers"]


# ------------------------------------------------------------------ candles
def test_candle_syncing_needs_the_token_and_a_measured_clock(api, world):
    body = {"timeframe": "M1", "count": 50}
    assert api.post("/api/market/candles/sync", json=body).status_code == 401
    r = api.post("/api/market/candles/sync", json=body, headers=HEADERS)
    assert r.status_code == 503 and r.json()["state"] == "offset_unknown"
    assert api.get("/api/market/candles").json()["count"] == 0
    tick_in_server(api, world)
    r = api.post("/api/market/candles/sync", json=body, headers=HEADERS)
    assert r.status_code == 200 and r.json()["stored_new"] == 49 and r.json()["offset_seconds"] == 7200
    got = api.get("/api/market/candles", params={"timeframe": "M1", "limit": 10}).json()
    assert got["count"] == 10 and got["symbol"] == "XAUUSD-VIP"
    times = [b["time"] for b in got["bars"]]
    assert times == sorted(times) and times[-1] <= world.now and world.now - times[-1] < 180
    assert set(got["bars"][0]) == {"time", "open", "high", "low", "close", "tick_volume", "spread", "offset_basis"}


@pytest.mark.parametrize("body", [{"timeframe": "W1", "count": 5}, {"timeframe": "M1", "count": 0},
                                  {"timeframe": "M1", "count": 5001}, {"count": 5}, {"timeframe": "M1", "count": "x"}])
def test_bad_sync_requests_are_422(api, body):
    assert api.post("/api/market/candles/sync", json=body, headers=HEADERS).status_code == 422


@pytest.mark.parametrize("params", [{"timeframe": "W1"}, {"limit": 0}, {"limit": 5001}, {"limit": "x"}])
def test_bad_candle_queries_are_422(api, params):
    assert api.get("/api/market/candles", params=params).status_code == 422


# ------------------------------------------------------------------ health
def test_health_with_everything_live_has_exactly_one_blocker_left(api, world):
    tick_in_server(api, world)
    api.get("/api/market/status")
    h = api.get("/api/health").json()
    assert h["broker"]["status"] == "ok" and h["broker"]["account_kind"] == "demo"
    assert h["market_data"]["status"] == "ok" and h["market_data"]["freshness"] == "fresh"
    assert h["trading_ready"] == {"ready": False, "blockers": ["execution: not built yet (Stage 10)"]}
    assert not all_keys(h) & BANNED


def test_market_events_appear_in_the_activity_log(api, world):
    tick_in_server(api, world)
    got = api.get("/api/events", params={"type_prefix": "marketdata."}).json()
    kinds = [e["type"] for e in (got["events"] if isinstance(got, dict) else got)]
    assert "marketdata.connected" in kinds and "marketdata.server_offset_changed" in kinds


# ------------------------------------------------------------------ the poller
def poller_app(settings, world, fake, **changes):
    client = InProcessClient(make_bridge(fake, world), world)
    return create_app(replace(settings, market_poll_seconds=0.05, candle_sync_seconds=0, **changes),
                      clock=world.utc, market_client=client)


def make_bridge(fake, world):
    from fakemt5 import BRIDGE_KEY, load_bridge
    return load_bridge().BridgeApp(fake, BRIDGE_KEY.encode(), [fake.symbol], clock=world, monotonic=world,
                                   log=lambda t: None)


def test_the_background_poller_keeps_the_state_current_and_stops_with_the_app(market_settings, world):
    fake = FakeMT5(world, auto_advance=1.0)  # every tick request moves the clock one second
    app = poller_app(market_settings, world, fake)
    with TestClient(app) as c:
        assert wait_for(lambda: c.get("/api/health").json()["market_data"]["status"] == "ok")
        assert wait_for(lambda: "marketdata.server_offset_changed" in
                        [e["type"] for e in c.get("/api/events", params={"type_prefix": "marketdata."}).json()["events"]])
        assert c.get("/api/health").json()["broker"]["status"] == "ok"
    calls = len(fake.calls)
    time.sleep(0.4)
    assert len(fake.calls) == calls  # nothing polls after shutdown


def test_the_poller_notices_a_lost_connection_on_its_own(market_settings, world):
    fake = FakeMT5(world, auto_advance=1.0)
    app = poller_app(market_settings, world, fake)
    with TestClient(app) as c:
        assert wait_for(lambda: c.get("/api/health").json()["broker"]["status"] == "ok")
        fake.connected = False  # MT5 loses the broker; nobody is looking at the dashboard
        assert wait_for(lambda: c.get("/api/health").json()["broker"]["status"] == "disconnected")
        kinds = [e["type"] for e in c.get("/api/events", params={"type_prefix": "marketdata."}).json()["events"]]
        assert kinds.count("marketdata.disconnected") == 1
        fake.connected = True
        assert wait_for(lambda: c.get("/api/health").json()["broker"]["status"] == "ok")


def test_the_poller_survives_a_crash_inside_a_cycle(market_settings, world):
    fake = FakeMT5(world, auto_advance=1.0)
    app = poller_app(market_settings, world, fake)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) <= 2:
            raise RuntimeError("unexpected")
        return {"ok": True}
    app.state.core.market.run_cycle = flaky
    with TestClient(app):
        assert wait_for(lambda: len(calls) >= 4)


def test_no_poller_runs_when_polling_is_switched_off(market_settings, world, market_client, fake):
    with TestClient(create_app(market_settings, clock=world.utc, market_client=market_client)) as c:  # poll = 0
        time.sleep(0.3)
        assert fake.calls == [] and c.get("/api/health").json()["broker"]["status"] == "unavailable"
