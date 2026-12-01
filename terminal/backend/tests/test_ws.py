import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from goldterm.app import create_app


@pytest.fixture
def client(settings, clock):
    with TestClient(create_app(settings, clock=clock)) as c:
        yield c


def core_of(client):
    return client.app.state.core


def read_events(ws, count):
    """Next `count` event messages, skipping heartbeats."""
    got = []
    for _ in range(count * 20 + 20):
        msg = ws.receive_json()
        if msg["kind"] == "event":
            got.append(msg["event"])
            if len(got) == count:
                return got
    raise AssertionError("expected %d events, got %d" % (count, len(got)))


def test_hello_then_replay_in_order(client):
    last = core_of(client).bus.last_seq()
    with client.websocket_connect("/ws/activity?since=0") as ws:
        hello = ws.receive_json()
        assert hello["kind"] == "hello" and hello["last_seq"] == last
        assert hello["resume_from"] == 0 and hello["cursor_reset"] is False
        events = read_events(ws, last)
    assert [e["seq"] for e in events] == list(range(1, last + 1))
    assert "system.startup" in [e["type"] for e in events]


def test_live_events_arrive_without_asking(client):
    with client.websocket_connect("/ws/activity") as ws:
        assert ws.receive_json()["kind"] == "hello"
        core_of(client).bus.publish("test", "test.ping", "hello", data={"n": 1})
        (event,) = read_events(ws, 1)
    assert event["type"] == "test.ping" and event["data"] == {"n": 1}


def test_a_reconnect_resumes_with_no_gap_and_no_duplicate(client):
    bus = core_of(client).bus
    with client.websocket_connect("/ws/activity?since=0") as ws:
        ws.receive_json()
        seen = read_events(ws, bus.last_seq())
    cursor = seen[-1]["seq"]
    published = [bus.publish("test", "test.n%d" % i, "x").seq for i in range(3)]
    with client.websocket_connect("/ws/activity?since=%d" % cursor) as ws:
        ws.receive_json()
        again = read_events(ws, 3)
    assert [e["seq"] for e in again] == published == [cursor + 1, cursor + 2, cursor + 3]


def test_a_type_prefix_filters_the_stream(client):
    with client.websocket_connect("/ws/activity?type_prefix=safety.") as ws:
        ws.receive_json()
        core_of(client).bus.publish("test", "test.noise", "not wanted")
        client.post("/api/safety/kill-switch/engage", json={"reason": "wanted"})
        (event,) = read_events(ws, 1)
    assert event["type"] == "safety.kill_switch.engaged"


def test_a_cursor_from_a_newer_database_is_reset_and_flagged(client):
    last = core_of(client).bus.last_seq()
    with client.websocket_connect("/ws/activity?since=999999") as ws:
        hello = ws.receive_json()
    assert hello["cursor_reset"] is True and hello["resume_from"] == last


def test_heartbeats_keep_an_idle_link_alive(client):
    with client.websocket_connect("/ws/activity") as ws:
        assert ws.receive_json()["kind"] == "hello"
        beat = ws.receive_json()
    assert beat["kind"] == "heartbeat" and "server_time" in beat


def test_a_web_page_from_another_origin_cannot_read_the_stream(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/activity", headers={"origin": "http://evil.example"}):
            pass


def test_the_dashboard_origin_and_non_browser_clients_are_accepted(client):
    with client.websocket_connect("/ws/activity", headers={"origin": "http://localhost:5173"}) as ws:
        assert ws.receive_json()["kind"] == "hello"
    with client.websocket_connect("/ws/activity") as ws:
        assert ws.receive_json()["kind"] == "hello"


def test_a_negative_cursor_is_refused(client):
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/activity?since=-5"):
            pass
