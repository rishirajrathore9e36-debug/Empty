"""The market data service against the real bridge application and the MT5 test double (no sockets)."""
import logging
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from fakemt5 import BRIDGE_KEY, InProcessClient, feed
from goldterm.core import build_core
from goldterm.db.models import Candle, SystemState
from goldterm.marketdata.errors import (BridgeBadResponse, BridgeUnavailable, MarketDataError, NoData, NotConfigured,
                                        OffsetUnknown)
from goldterm.marketdata.service import MarketDataService, next_delay
from goldterm.timeutil import parse_iso
from helpers import all_keys

BANNED_IN_HEALTH = {"bid", "ask", "price", "last", "balance", "equity", "margin", "profit"}


def events(core, prefix="marketdata."):
    return core.bus.read_since(0, 5000, type_prefix=prefix)


def types(core, prefix="marketdata."):
    return [e.type for e in events(core, prefix)]


def candle_rows(core, timeframe="M1"):
    with core.session_factory() as session:
        return list(session.scalars(select(Candle).where(Candle.timeframe == timeframe).order_by(Candle.server_time)))


# ------------------------------------------------------------------ not configured
def test_without_a_bridge_everything_says_so_and_nothing_is_invented(core):
    svc = core.market
    assert not svc.configured
    broker, market = svc.components()
    assert broker["status"] == market["status"] == "not_configured"
    status = svc.status()
    assert status["state"] == "not_configured" and status["last_known_tick"] is None and status["bridge"] is None
    for call in (svc.fetch_tick, svc.fetch_symbol, svc.fetch_account, lambda: svc.sync_candles("M1", 10)):
        with pytest.raises(NotConfigured):
            call()
    assert svc.read_candles("M1", 10)["bars"] == []
    assert svc.run_cycle() == {"ok": False, "error": "not_configured"}
    assert not (all_keys(broker) | all_keys(market)) & BANNED_IN_HEALTH


# ------------------------------------------------------------------ ticks and the broker clock
def test_a_tick_is_real_and_its_time_is_corrected_from_broker_time_to_utc(market_core, world):
    svc = market_core.market
    world.advance(1)
    t = svc.fetch_tick()
    assert (t["bid"], t["ask"]) == (3612.88, 3613.15) and t["spread"] == pytest.approx(0.27)
    assert t["offset_seconds"] == 7200 and t["offset_source"] == "provisional"
    assert t["time_server"] == int(world.now - 0.4 + 7200)  # the broker's two-hours-ahead clock, as MT5 gives it
    assert parse_iso(t["time_utc"]).timestamp() == pytest.approx(world.now - 0.4, abs=0.002)  # the real moment
    assert t["age_seconds"] == pytest.approx(0.4, abs=0.01) and t["freshness"] == "fresh" and t["usable"] is True


def test_three_distinct_ticks_confirm_the_offset_announce_it_and_persist_it(market_core, world):
    svc = market_core.market
    t = feed(svc, world, 3)
    assert t["offset_source"] == "observed"
    changes = [e for e in events(market_core) if e.type == "marketdata.server_offset_changed"]
    assert len(changes) == 1 and changes[0].level == "info" and changes[0].data["offset_seconds"] == 7200
    assert changes[0].data["previous_seconds"] is None
    feed(svc, world, 20)
    assert types(market_core).count("marketdata.server_offset_changed") == 1  # not repeated on every tick
    with market_core.session_factory() as session:
        stored = session.get(SystemState, "marketdata.server_offset").value
    assert stored["offset_seconds"] == 7200 and stored["valid_from_server"] > 0


def test_a_restart_remembers_the_offset_but_does_not_treat_it_as_live(market_core, market_settings, world, market_client):
    feed(market_core.market, world, 3)
    again = MarketDataService(market_settings, market_core.session_factory, market_core.bus, client=market_client,
                              clock=world.utc)
    world.advance(1)
    t = again.fetch_tick()
    assert t["offset_source"] == "persisted" and t["offset_seconds"] == 7200
    with pytest.raises(OffsetUnknown):  # candles need a measurement made in this run
        again.sync_candles("M1", 10)


def test_a_tick_from_a_closed_market_is_stale_by_the_remembered_offset_not_fresh(market_core, market_settings, world,
                                                                              market_client, fake):
    feed(market_core.market, world, 3)
    again = MarketDataService(market_settings, market_core.session_factory, market_core.bus, client=market_client,
                              clock=world.utc)
    for age in (3000, 2 * 86400):  # 50 minutes, and a weekend
        fake.tick_age = age
        world.advance(1)
        t = again.fetch_tick()
        assert t["freshness"] == "stale" and t["usable"] is False and t["age_seconds"] == pytest.approx(age, abs=1)
        assert t["offset_source"] == "persisted"


def test_with_no_offset_known_an_old_tick_has_unknown_freshness(market_core, world, fake):
    fake.tick_age = 2400
    world.advance(1)
    t = market_core.market.fetch_tick()
    assert t["freshness"] == "unknown" and t["age_seconds"] is None and t["time_utc"] is None and t["usable"] is False
    assert t["offset_source"] == "unknown"
    assert market_core.market.components()[1]["status"] == "unavailable"


def test_freshness_changes_are_published_once_per_transition(market_core, world, fake):
    svc = market_core.market
    assert feed(svc, world, 3)["freshness"] == "fresh"
    fake.tick_age = 90
    t = feed(svc, world, 5)
    assert t["freshness"] == "stale" and t["offset_source"] == "observed"
    fake.tick_age = 30
    assert feed(svc, world, 3)["freshness"] == "delayed"  # between fresh and stale: no event of its own
    fake.tick_age = 0.4
    assert feed(svc, world, 3)["freshness"] == "fresh"
    assert types(market_core).count("marketdata.tick_stale") == 1
    assert types(market_core).count("marketdata.tick_fresh") == 2
    stale = [e for e in events(market_core) if e.type == "marketdata.tick_stale"][0]
    assert stale.level == "warning" and stale.data["freshness"] == "stale"


def test_a_tick_dated_in_the_future_is_a_clock_error(market_core, world, fake):
    feed(market_core.market, world, 3)
    fake.tick_age = -60
    t = feed(market_core.market, world, 1)
    assert t["freshness"] == "clock_error" and t["usable"] is False
    assert [e.data["freshness"] for e in events(market_core) if e.type == "marketdata.tick_stale"] == ["clock_error"]


@pytest.mark.parametrize("change,exc", [
    (dict(bid=3613.5, ask=3613.0), BridgeBadResponse), (dict(bid=0.0), NoData), (dict(ask=0.0), NoData)])
def test_a_bad_tick_is_refused_and_leaves_no_trace(market_core, world, fake, change, exc):
    svc = market_core.market
    good = feed(svc, world, 3)
    for name, value in change.items():
        setattr(fake, name, value)
    world.advance(1)
    with pytest.raises(exc):
        svc.fetch_tick()
    assert svc.status()["last_known_tick"]["bid"] == good["bid"]  # the last real tick is still the last real tick
    assert types(market_core).count("marketdata.disconnected") == 0  # bad data is not a lost connection


@pytest.mark.parametrize("override", [
    dict(symbol="EURUSD"), dict(bid=None), dict(ask="3613"), dict(bid=True), dict(time=None), dict(time=0),
    dict(time=-5), dict(time_msc=1), dict(time=1.5), dict(bid=float("nan"))])
def test_malformed_tick_replies_are_refused(market_core, override):
    reply = {"symbol": "XAUUSD-VIP", "bid": 3612.88, "ask": 3613.15, "last": 0.0, "time": 1796205599,
             "time_msc": 1796205599600, "bridge_epoch_ms": 1796198400000}
    reply.update(override)
    with pytest.raises(MarketDataError):
        market_core.market._parse_tick(reply)


def test_a_failing_event_log_does_not_stop_market_data(market_core, world, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(market_core.bus, "publish", broken)
    monkeypatch.setattr(market_core.bus, "stage", broken)
    with caplog.at_level(logging.ERROR):
        t = feed(market_core.market, world, 3)
    assert t["offset_source"] == "observed" and t["bid"] == 3612.88


# ------------------------------------------------------------------ connection state
def test_losing_and_regaining_the_bridge_is_one_event_each(market_core, market_client, world):
    svc = market_core.market
    assert svc.run_cycle()["ok"] is True
    market_client.fail = BridgeUnavailable("cable pulled")
    for _ in range(5):
        assert svc.run_cycle() == {"ok": False, "error": "bridge_unreachable"}
    market_client.fail = None
    assert svc.run_cycle()["ok"] is True
    assert types(market_core).count("marketdata.disconnected") == 1
    assert types(market_core).count("marketdata.connected") == 2
    down = [e for e in events(market_core) if e.type == "marketdata.disconnected"][0]
    assert down.level == "warning" and down.data["reason"] == "bridge_unreachable"


def test_mt5_itself_being_down_is_a_disconnect_with_its_own_reason(market_core, fake, world):
    svc = market_core.market
    svc.run_cycle()
    fake.connected = False
    assert svc.run_cycle() == {"ok": False, "error": "mt5_unavailable"}
    assert svc.status()["state"] == "disconnected" and svc.status()["reason"] == "mt5_unavailable"
    fake.connected = True
    assert svc.run_cycle()["ok"] is True and svc.status()["state"] == "connected"


def test_a_forged_reply_or_a_wrong_key_means_disconnected_never_data(market_core, market_client, bridge_app, world):
    svc = market_core.market
    market_client.tamper = lambda status, headers, raw: (status, headers, raw.replace(b"true", b"fals"))
    assert svc.run_cycle() == {"ok": False, "error": "bad_response"}
    assert svc.status()["state"] == "disconnected" and svc.status()["last_known_tick"] is None
    market_client.tamper = None
    wrong = InProcessClient(bridge_app, world, key="a-different-key-0123456789abcdefghijk")
    other = build_core(replace(market_core.settings, database_url=market_core.settings.database_url + "-2"),
                       clock=world.utc, market_client=wrong)
    try:
        assert other.market.run_cycle() == {"ok": False, "error": "auth_failed"}
        assert other.market.status()["state"] == "disconnected"
    finally:
        other.close()


def test_status_never_raises_and_flags_the_last_known_tick_with_its_age(market_core, market_client, world):
    svc = market_core.market
    svc.run_cycle()
    feed(svc, world, 3)
    assert svc.status()["state"] == "connected" and svc.status()["account"]["kind"] == "demo"
    market_client.fail = BridgeUnavailable("down")
    world.advance(100)
    s = svc.status()
    assert s["state"] == "disconnected" and s["reason"] == "bridge_unreachable"
    last = s["last_known_tick"]
    assert last["bid"] == 3612.88 and last["age_seconds"] == pytest.approx(100.4, abs=1) and last["freshness"] == "stale"
    assert last["age_basis"] == "backend_clock"


def test_status_with_no_data_ever_has_no_last_tick(market_core, market_client):
    market_client.fail = BridgeUnavailable("down")
    s = market_core.market.status()
    assert s["state"] == "disconnected" and s["last_known_tick"] is None


def test_status_describes_the_server_clock(market_core, world):
    svc = market_core.market
    feed(svc, world, 3)
    s = svc.status()["server_time"]
    assert s["offset_seconds"] == 7200 and s["source"] == "observed" and s["confirmed_recently"] is True
    world.advance(601)
    assert svc.status()["server_time"]["confirmed_recently"] is False


def test_health_components_follow_reality_and_carry_no_prices(market_core, market_client, world, fake):
    svc = market_core.market
    assert svc.components()[0]["status"] == "unavailable"  # configured but no contact yet: not "ok"
    svc.run_cycle()
    feed(svc, world, 3)
    broker, market = svc.components()
    assert broker["status"] == "ok" and broker["account_kind"] == "demo" and broker["server"] == "VTMarkets-Demo"
    assert market["status"] == "ok" and market["freshness"] == "fresh"
    assert not (all_keys(broker) | all_keys(market)) & BANNED_IN_HEALTH
    for age, expected in [(30, "delayed"), (90, "stale"), (-60, "clock_error")]:
        fake.tick_age = age
        feed(svc, world, 1)
        assert svc.components()[1]["status"] == expected
    fake.tick_age = 0.4
    world.advance(200)  # nobody has talked to the bridge for 200 s
    assert [c["status"] for c in svc.components()] == ["unavailable", "unavailable"]
    market_client.fail = BridgeUnavailable("down")
    svc.run_cycle()
    broker, market = svc.components()
    assert broker["status"] == "disconnected" and market["status"] == "unavailable"


# ------------------------------------------------------------------ candles
def test_candles_cannot_be_stored_until_the_offset_is_measured(market_core, world):
    svc = market_core.market
    with pytest.raises(OffsetUnknown):
        svc.sync_candles("M1", 50)
    feed(svc, world, 2)  # provisional only
    with pytest.raises(OffsetUnknown):
        svc.sync_candles("M1", 50)
    assert candle_rows(market_core) == []
    feed(svc, world, 1)
    assert svc.sync_candles("M1", 50)["stored_new"] == 49


def test_candles_are_stored_at_their_true_utc_time_and_only_when_complete(market_core, world, fake):
    svc = market_core.market
    feed(svc, world, 3)
    r = svc.sync_candles("M1", 100)
    assert (r["received"], r["dropped_still_forming"], r["stored_new"]) == (100, 1, 99)
    rows = candle_rows(market_core)
    assert len(rows) == 99
    tick_server = fake.symbol_info_tick(fake.symbol).time
    for row in rows:
        assert row.open_time.timestamp() == row.server_time - 7200 and row.offset_seconds == 7200
        assert row.open_time <= world.utc()  # without the correction every bar would be two hours in the future
        assert row.server_time + 60 <= tick_server  # the broker's own clock has passed the end of every stored bar
        assert row.symbol == "XAUUSD-VIP" and row.low <= min(row.open, row.close) <= max(row.open, row.close) <= row.high
    assert world.utc() - rows[-1].open_time < timedelta(minutes=3)


def test_every_timeframe_lands_on_its_own_grid(market_core, world):
    svc = market_core.market
    feed(svc, world, 3)
    for tf, step in [("M1", 60), ("M5", 300), ("M15", 900), ("M30", 1800), ("H1", 3600), ("H4", 14400), ("D1", 86400)]:
        r = svc.sync_candles(tf, 30)
        assert r["stored_new"] == 29 and r["dropped_misaligned"] == 0, tf
        assert all(row.server_time % step == 0 for row in candle_rows(market_core, tf))


def test_syncing_twice_changes_nothing_and_a_new_bar_adds_exactly_one(market_core, world):
    svc = market_core.market
    feed(svc, world, 3)
    svc.sync_candles("M1", 100)
    again = svc.sync_candles("M1", 100)
    assert (again["stored_new"], again["updated"], again["unchanged"]) == (0, 0, 99)
    feed(svc, world, 60)
    assert svc.sync_candles("M1", 100)["stored_new"] == 1
    with market_core.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Candle)) == 100


def test_a_late_correction_from_the_broker_updates_the_stored_bar(market_core, world, fake):
    svc = market_core.market
    feed(svc, world, 3)
    svc.sync_candles("M1", 50)
    before = [(r.server_time, r.open_time, r.close) for r in candle_rows(market_core)]
    fake.price_shift = 5.0
    r = svc.sync_candles("M1", 50)
    assert (r["updated"], r["stored_new"]) == (49, 0)
    after = [(r.server_time, r.open_time, r.close) for r in candle_rows(market_core)]
    assert [(a[0], a[1]) for a in after] == [(b[0], b[1]) for b in before]  # same bars, same times
    assert all(a[2] == b[2] + 5.0 for a, b in zip(after, before))


def test_bars_older_than_the_measurement_are_marked_assumed_newer_ones_observed(market_core, world):
    svc = market_core.market
    feed(svc, world, 3)
    first = svc.sync_candles("M1", 100)
    assert first["assumed_offset"] == 99  # all of it is history from before the offset was measured
    feed(svc, world, 200)
    second = svc.sync_candles("M1", 100)
    valid_from = svc.status()["server_time"]["valid_from_server_time"]
    rows = candle_rows(market_core)
    assert second["stored_new"] >= 2 and 0 < second["assumed_offset"] < second["stored_new"] or second["assumed_offset"] <= 1
    for row in rows:
        assert row.offset_basis == ("observed" if row.server_time >= valid_from else "assumed")
    assert any(r.offset_basis == "observed" for r in rows)
    read = svc.read_candles("M1", 500)
    assert read["assumed_offset_bars"] == sum(1 for r in rows if r.offset_basis == "assumed")


def test_misaligned_and_impossible_bars_are_dropped_and_counted(market_core, world, fake):
    svc = market_core.market
    feed(svc, world, 3)

    def poison(rows):
        rows = list(rows)
        t = rows[10]
        rows[10] = (t[0] + 7, *t[1:])  # not on the minute grid
        u = rows[20]
        rows[20] = (u[0], u[1], u[3] - 5, u[3], u[4], *u[5:])  # high below low
        return rows
    fake.rates_mutator = poison
    r = svc.sync_candles("M1", 100)
    assert (r["dropped_misaligned"], r["dropped_invalid"], r["stored_new"]) == (1, 1, 97)
    assert all(row.server_time % 60 == 0 for row in candle_rows(market_core))


def test_a_nan_bar_never_reaches_the_database(market_core, world, fake):
    svc = market_core.market
    feed(svc, world, 3)
    fake.rates_mutator = lambda rows: rows[:5] + [(rows[5][0], float("nan"), *rows[5][2:])] + rows[6:]
    r = svc.sync_candles("M1", 50)
    assert r["bridge_invalid_bars"] == 1 and r["stored_new"] == 48


def test_malformed_candle_replies_store_nothing(market_core, world, fake):
    svc = market_core.market
    feed(svc, world, 3)
    fake.rates_mutator = lambda rows: rows[:10] + [rows[9]] + rows[10:]  # a repeated time: not increasing
    with pytest.raises(BridgeBadResponse):
        svc.sync_candles("M1", 50)
    assert candle_rows(market_core) == []


@pytest.mark.parametrize("change", [
    dict(symbol="EURUSD"), dict(timeframe="H1"), dict(fields=["time"]), dict(bars="x"), dict(invalid_bars=None),
    dict(latest_tick_time=-1), dict(bars=[[1, 2, 3]]), dict(bars=[[60, 1.0, 2.0, 0.5, 1.5, 1, 1]]),
    dict(bars=[[60, 1.0, 2.0, 0.5, 1.5, 1, 1, 0], [60, 1.0, 2.0, 0.5, 1.5, 1, 1, 0]]),
    dict(bars=[[60, True, 2.0, 0.5, 1.5, 1, 1, 0]]), dict(bars=[[60, 1.0, 2.0, 0.5, 1.5, "1", 1, 0]])])
def test_candle_reply_validation(market_core, change):
    reply = {"symbol": "XAUUSD-VIP", "timeframe": "M1", "fields": ["time", "open", "high", "low", "close",
             "tick_volume", "spread", "real_volume"], "bars": [[60, 1.0, 2.0, 0.5, 1.5, 1, 1, 0]],
             "invalid_bars": 0, "latest_tick_time": 1000}
    assert market_core.market._parse_bars(reply, "M1")[1] == 1000
    reply.update(change)
    with pytest.raises(MarketDataError):
        market_core.market._parse_bars(reply, "M1")


def test_without_a_latest_tick_it_is_unknown_which_bar_is_forming(market_core, world, fake):
    svc = market_core.market
    feed(svc, world, 3)
    fake.tick_available = False
    with pytest.raises(NoData):
        svc.sync_candles("M1", 50)
    assert candle_rows(market_core) == []


def test_an_old_measurement_is_not_good_enough(market_core, world):
    svc = market_core.market
    feed(svc, world, 3)
    world.advance(700)
    with pytest.raises(OffsetUnknown, match="last confirmed"):
        svc.sync_candles("M1", 50)
    assert candle_rows(market_core) == []


def test_read_candles_returns_the_newest_in_order(market_core, world):
    svc = market_core.market
    feed(svc, world, 3)
    svc.sync_candles("M1", 100)
    r = svc.read_candles("M1", 10)
    times = [b["time"] for b in r["bars"]]
    assert r["count"] == 10 and times == sorted(times) and times[-1] - times[0] == 9 * 60
    assert times[-1] == candle_rows(market_core)[-1].server_time - 7200
    assert svc.read_candles("M5", 10)["bars"] == []
    with pytest.raises(ValueError):
        svc.read_candles("W1", 10)
    with pytest.raises(ValueError):
        svc.sync_candles("M1", 0)
    with pytest.raises(ValueError):
        svc.sync_candles("M1", 5001)


def test_a_candle_sync_is_announced_in_the_activity_log(market_core, world):
    svc = market_core.market
    feed(svc, world, 3)
    svc.sync_candles("M1", 20)
    synced = [e for e in events(market_core) if e.type == "marketdata.candles_synced"]
    assert len(synced) == 1 and synced[0].data["stored_new"] == 19 and synced[0].data["timeframe"] == "M1"


# ------------------------------------------------------------------ a daylight-saving style jump
def test_nothing_marked_observed_is_ever_misplaced_when_the_broker_clock_jumps(market_core, world, fake):
    svc = market_core.market
    feed(svc, world, 3)
    svc.sync_candles("M1", 200)
    feed(svc, world, 600)
    svc.sync_candles("M1", 200)
    jump = world.now + 300
    fake.set_offset(10800, jump)  # at `jump` the broker's server clock moves one hour forward
    feed(svc, world, 301)  # the first tick after the jump arrives
    with pytest.raises(OffsetUnknown, match="waiting for confirmation"):  # the newest tick already disagrees
        svc.sync_candles("M1", 400)
    feed(svc, world, 4)
    assert svc.status()["server_time"]["offset_seconds"] == 10800
    feed(svc, world, 130)  # long enough for the first whole candle after the jump to complete
    change = [e for e in events(market_core) if e.type == "marketdata.server_offset_changed"][-1]
    assert (change.level, change.data["previous_seconds"], change.data["offset_seconds"]) == ("warning", 7200, 10800)
    with market_core.session_factory() as session:
        assert session.get(SystemState, "marketdata.server_offset").value["offset_seconds"] == 10800
    svc.sync_candles("M1", 400)
    rows = candle_rows(market_core)
    wrong_but_flagged = 0
    for row in rows:
        true_utc = row.server_time - fake._bar_offset(row.server_time)
        placed_right = row.open_time.timestamp() == true_utc
        if row.offset_basis == "observed":
            assert placed_right, "an 'observed' candle is misplaced"
        wrong_but_flagged += (not placed_right) and row.offset_basis == "assumed"
        assert row.open_time <= world.utc()
    assert wrong_but_flagged > 0 and any(r.offset_basis == "observed" for r in rows)  # the case really happened
    assert {r.offset_seconds for r in rows if r.offset_basis == "observed"} == {7200, 10800}
    # re-syncing never rewrites the time of a candle that is already stored
    stored = {r.server_time: r.open_time for r in rows}
    svc.sync_candles("M1", 400)
    after = {r.server_time: r.open_time for r in candle_rows(market_core)}
    assert all(after[key] == value for key, value in stored.items())


# ------------------------------------------------------------------ polling
def test_the_polling_cycle_syncs_candles_on_schedule_and_announces_only_the_first(market_settings, world, market_client):
    settings = replace(market_settings, candle_sync_seconds=60, candle_timeframes=("M1", "H1"), candle_backfill=50)
    core = build_core(settings, clock=world.utc, market_client=market_client)
    try:
        for _ in range(3):
            world.advance(1)
            core.market.run_cycle()
        assert len(candle_rows(core, "M1")) == 49 and len(candle_rows(core, "H1")) == 49
        world.advance(1)
        core.market.run_cycle()  # not due again yet
        world.advance(61)
        core.market.run_cycle()  # due: refreshes the newest bars
        assert types(core).count("marketdata.candles_synced") == 2  # one per timeframe, for the backfill only
    finally:
        core.close()


def test_the_cycle_never_syncs_when_candle_syncing_is_off(market_core, world):
    for _ in range(5):
        world.advance(1)
        market_core.market.run_cycle()
    assert candle_rows(market_core) == []


def test_the_poll_delay_backs_off_and_is_capped():
    assert [next_delay(5, n) for n in range(6)] == [5, 10, 20, 30, 30, 30]
    assert next_delay(60, 3) == 60 and next_delay(0.05, 30) == 30
