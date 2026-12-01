import asyncio
import threading
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from goldterm.db.models import Event
from goldterm.safety.modes import Mode


def test_publish_persists_with_increasing_sequence_numbers(core):
    a = core.bus.publish("test", "test.one", "first")
    b = core.bus.publish("test", "test.two", "second", "warning", {"k": 1})
    assert b.seq == a.seq + 1
    rows = core.bus.read_since(0)
    assert [r.type for r in rows] == ["test.one", "test.two"]
    assert rows[1].level == "warning" and rows[1].data == {"k": 1}
    assert core.bus.last_seq() == b.seq


def test_read_since_and_filters(core):
    core.bus.publish("test", "alpha.x", "1")
    mid = core.bus.publish("test", "beta.y", "2", "error")
    core.bus.publish("test", "alpha.z", "3")
    assert [r.type for r in core.bus.read_since(mid.seq)] == ["alpha.z"]
    assert [r.type for r in core.bus.read_since(0, type_prefix="alpha.")] == ["alpha.x", "alpha.z"]
    assert [r.type for r in core.bus.read_since(0, level="error")] == ["beta.y"]
    assert [r.type for r in core.bus.read_latest(2)] == ["beta.y", "alpha.z"]
    assert core.bus.read_since(0, limit=1)[0].type == "alpha.x"


def test_a_percent_sign_in_a_prefix_is_not_a_wildcard(core):
    core.bus.publish("test", "alpha.x", "1")
    assert core.bus.read_since(0, type_prefix="%") == []


@pytest.mark.parametrize("bad", ["ping", "Safety.Kill", "safety..x", "safety.", ".x", "safety.kill switch"])
def test_bad_event_types_are_refused(core, bad):
    with pytest.raises(ValueError):
        core.bus.publish("test", bad, "x")


def test_bad_level_source_and_message_are_refused(core):
    with pytest.raises(ValueError):
        core.bus.publish("test", "test.a", "x", level="loud")
    with pytest.raises(ValueError):
        core.bus.publish("Bad Source", "test.a", "x")
    with pytest.raises(ValueError):
        core.bus.publish("test", "test.a", "x" * 2001)


def test_event_data_must_be_plain_and_finite(core):
    with pytest.raises(TypeError):
        core.bus.publish("test", "test.obj", "x", data={"o": object()})
    with pytest.raises(ValueError):
        core.bus.publish("test", "test.nan", "x", data={"v": float("nan")})
    with pytest.raises(ValueError):
        core.bus.publish("test", "test.naive", "x", data={"t": datetime(2026, 1, 1)})
    with pytest.raises(TypeError):
        core.bus.publish("test", "test.keys", "x", data={1: "a"})


def test_enums_datetimes_and_sets_are_converted(core, clock):
    rec = core.bus.publish("test", "test.conv", "x", data={
        "mode": Mode.PAPER, "at": clock(), "tags": {"b", "a"}, "nested": [{"m": Mode.SIGNAL_ONLY}]})
    assert rec.data == {"mode": "paper", "at": "2026-11-30T12:00:00Z", "tags": ["a", "b"],
                        "nested": [{"m": "signal_only"}]}


def test_timestamps_come_back_as_utc(core, clock):
    core.bus.publish("test", "test.ts", "x")
    ts = core.bus.read_since(0)[0].ts
    assert ts.tzinfo is not None and ts.utcoffset().total_seconds() == 0
    assert ts == clock()


def test_events_are_append_only(core):
    core.bus.publish("test", "test.one", "x")
    with pytest.raises(Exception, match="append-only"):
        with core.session_factory.begin() as session:
            session.scalars(select(Event)).first().message = "tampered"
    with pytest.raises(Exception, match="append-only"):
        with core.session_factory.begin() as session:
            session.delete(session.scalars(select(Event)).first())
    assert core.bus.read_since(0)[0].message == "x"


def test_a_staged_event_vanishes_if_its_transaction_rolls_back(core):
    before = core.bus.last_seq()
    with pytest.raises(RuntimeError):
        with core.session_factory.begin() as session:
            core.bus.stage(session, "test", "test.rolled_back", "x")
            raise RuntimeError("boom")
    assert core.bus.last_seq() == before


def test_subscribers_are_woken_from_another_thread(core):
    async def scenario():
        sub = core.bus.subscribe()
        worker = threading.Thread(target=lambda: core.bus.publish("test", "test.ping", "x"))
        worker.start()
        await asyncio.wait_for(sub.event.wait(), 3)
        worker.join()
        sub.close()

    asyncio.run(scenario())


def test_a_closed_subscription_is_not_woken(core):
    async def scenario():
        sub = core.bus.subscribe()
        sub.close()
        core.bus.publish("test", "test.ping", "x")
        await asyncio.sleep(0.05)
        assert not sub.event.is_set()

    asyncio.run(scenario())
