import logging
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from goldterm.app import create_app
from helpers import ADMIN, HEADERS, all_keys, arm_code_from


@pytest.fixture
def client(settings, clock):
    with TestClient(create_app(settings, clock=clock)) as c:
        yield c


@pytest.fixture
def live_client(live_settings, clock):
    with TestClient(create_app(live_settings, clock=clock)) as c:
        yield c


# ----------------------------------------------------------------- health
def test_health_reports_what_is_not_connected(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    h = r.json()
    assert h["status"] == "ok" and h["database"]["status"] == "ok"
    assert h["broker"]["status"] == "not_configured"
    assert h["market_data"]["status"] == "not_configured"
    assert h["macro"]["status"] == "not_configured" and h["agent"]["status"] == "not_configured"
    assert h["trading_ready"]["ready"] is False
    assert any(b.startswith("broker") for b in h["trading_ready"]["blockers"])
    assert any(b.startswith("market_data") for b in h["trading_ready"]["blockers"])
    assert "execution: not built yet (Stage 10)" in h["trading_ready"]["blockers"]


def test_health_contains_no_prices_or_account_figures(client):
    banned = {"bid", "ask", "price", "last", "balance", "equity", "margin", "profit"}
    assert not (all_keys(client.get("/api/health").json()) & banned)


def test_health_shows_the_kill_switch_as_a_blocker(client):
    client.post("/api/safety/kill-switch/engage", json={"reason": "test"})
    h = client.get("/api/health").json()
    assert any("kill switch" in b for b in h["trading_ready"]["blockers"])


# ----------------------------------------------------------------- events
def test_startup_events_are_real_and_recorded(client):
    events = client.get("/api/events").json()["events"]
    types = [e["type"] for e in events]
    assert "system.startup" in types and "safety.startup" in types
    startup = next(e for e in events if e["type"] == "system.startup")
    assert startup["data"]["default_mode"] == "paper" and startup["data"]["allow_live"] is False
    assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)


def test_events_since_returns_only_newer_ones(client):
    last = client.get("/api/events").json()["last_seq"]
    client.post("/api/safety/kill-switch/engage", json={"reason": "test"})
    body = client.get("/api/events", params={"since": last}).json()
    assert [e["type"] for e in body["events"]] == ["safety.kill_switch.engaged"]
    assert body["events"][0]["seq"] == last + 1 and body["last_seq"] == last + 1


def test_events_filters_and_validation(client):
    client.post("/api/safety/kill-switch/engage", json={"reason": "test"})
    only = client.get("/api/events", params={"type_prefix": "safety.kill"}).json()["events"]
    assert [e["type"] for e in only] == ["safety.kill_switch.engaged"]
    assert client.get("/api/events", params={"limit": 0}).status_code == 422
    assert client.get("/api/events", params={"limit": 1001}).status_code == 422
    assert client.get("/api/events", params={"since": -1}).status_code == 422
    assert client.get("/api/events", params={"level": "loud"}).status_code == 422


# ----------------------------------------------------------------- safety status and kill switch
def test_status_defaults(client):
    st = client.get("/api/safety").json()
    assert st["mode"] == "paper" and st["kill_switch"]["engaged"] is False
    assert st["live"] == {"allowed_by_server": False, "real_account_allowed": False,
                          "mode_is_live_capable": False, "armed": False, "armed_until": None,
                          "challenge_pending": False}


def test_engaging_the_kill_switch_needs_no_token_but_needs_a_reason(client):
    assert client.post("/api/safety/kill-switch/engage", json={}).status_code == 422
    assert client.post("/api/safety/kill-switch/engage", json={"reason": "   "}).status_code == 422
    r = client.post("/api/safety/kill-switch/engage", json={"reason": "market looks wrong"})
    assert r.status_code == 200 and r.json()["kill_switch"]["engaged"] is True
    assert client.get("/api/safety").json()["kill_switch"]["engaged"] is True


@pytest.mark.parametrize("path,body", [
    ("/api/safety/kill-switch/release", {"reason": "x"}),
    ("/api/safety/mode", {"mode": "signal_only"}),
    ("/api/safety/live/request-arm", None),
    ("/api/safety/live/arm", {"code": "abcd1234"}),
])
def test_everything_that_widens_permissions_needs_the_admin_token(client, path, body):
    assert client.post(path, json=body).status_code == 401
    assert client.post(path, json=body, headers={"X-Admin-Token": "wrong-token-wrong-token"}).status_code == 401


def test_release_works_with_the_token_and_failed_attempts_are_audited(client):
    client.post("/api/safety/kill-switch/engage", json={"reason": "test"})
    assert client.post("/api/safety/kill-switch/release", json={"reason": "x"}).status_code == 401
    bad = "wrong-token-wrong-token"
    client.post("/api/safety/kill-switch/release", json={"reason": "x"}, headers={"X-Admin-Token": bad})
    ok = client.post("/api/safety/kill-switch/release", json={"reason": "all clear"}, headers=HEADERS)
    assert ok.status_code == 200 and ok.json()["kill_switch"]["engaged"] is False
    events = client.get("/api/events").json()["events"]
    denied = [e for e in events if e["type"] == "api.auth.denied"]
    assert len(denied) == 2
    assert ADMIN not in str(events) and bad not in str(events)


def test_without_a_configured_token_admin_actions_are_refused_not_opened(settings, clock):
    with TestClient(create_app(replace(settings, admin_token=None), clock=clock)) as c:
        assert c.post("/api/safety/mode", json={"mode": "signal_only"}, headers=HEADERS).status_code == 503
        assert c.post("/api/safety/kill-switch/engage", json={"reason": "still works"}).status_code == 200


def test_unreadable_json_is_a_client_error(client):
    r = client.post("/api/safety/mode", content=b"{not json", headers={**HEADERS, "Content-Type": "application/json"})
    assert r.status_code == 422


# ----------------------------------------------------------------- mode and live
def test_mode_changes_need_the_token_and_validate_the_value(client):
    ok = client.post("/api/safety/mode", json={"mode": "signal_only"}, headers=HEADERS)
    assert ok.status_code == 200 and ok.json()["mode"] == "signal_only"
    assert client.post("/api/safety/mode", json={"mode": "turbo"}, headers=HEADERS).status_code == 422


def test_a_valid_token_cannot_select_live_when_the_server_forbids_it(client):
    r = client.post("/api/safety/mode", json={"mode": "automated_live"}, headers=HEADERS)
    assert r.status_code == 409
    body = r.json()
    assert body["denied"] is True and any("GT_ALLOW_LIVE" in x for x in body["reasons"])
    assert client.get("/api/safety").json()["mode"] == "paper"


def test_arming_over_http_needs_the_console_code(live_client, caplog):
    c = live_client
    bodies = []

    def call(method, path, **kw):
        r = getattr(c, method)(path, **kw)
        bodies.append(r.text)
        return r

    assert call("post", "/api/safety/mode", json={"mode": "automated_live"}, headers=HEADERS).status_code == 200
    with caplog.at_level(logging.WARNING, logger="goldterm.safety.arm"):
        r = call("post", "/api/safety/live/request-arm", headers=HEADERS)
    assert r.status_code == 200 and set(r.json()) == {"challenge_expires_at"}
    code = arm_code_from(caplog)
    wrong = call("post", "/api/safety/live/arm", json={"code": "00000000" if code != "00000000" else "11111111"},
                 headers=HEADERS)
    assert wrong.status_code == 409 and wrong.json()["denied"] is True
    ok = call("post", "/api/safety/live/arm", json={"code": code}, headers=HEADERS)
    assert ok.status_code == 200 and ok.json()["live"]["armed"] is True
    call("get", "/api/safety")
    call("get", "/api/events")
    call("get", "/api/health")
    assert all(code not in text for text in bodies)       # the code never travels over HTTP
    # and disarming is a safe-direction action that needs no token
    off = c.post("/api/safety/live/disarm")
    assert off.status_code == 200 and off.json()["live"]["armed"] is False


def test_arming_over_http_is_refused_when_the_server_forbids_live(client):
    r = client.post("/api/safety/live/request-arm", headers=HEADERS)
    assert r.status_code == 409 and any("GT_ALLOW_LIVE" in x for x in r.json()["reasons"])
