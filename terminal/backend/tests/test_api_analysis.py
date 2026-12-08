"""The analysis endpoints: they analyse what is stored and nothing else, say so when there is nothing, and refuse
stored data that fails validation. Candles are written straight into the database, so what comes back can be
compared with the pure library run on the very same bars."""
import json
import typing
from dataclasses import replace
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from analysis_helpers import T0, walk
from goldterm.analysis import AnalysisConfig, Bar, MtfConfig, STEP_SECONDS, analyze, mtf_report, prior_levels
from goldterm.api import market as market_api
from goldterm.app import create_app
from goldterm.db.models import Candle
from goldterm.marketdata.service import TIMEFRAME_SECONDS
from helpers import HEADERS

FIVE = ("D1", "H4", "H1", "M15", "M5")


@pytest.fixture
def api(settings, clock):
    with TestClient(create_app(settings, clock=clock)) as c:
        yield c


def core_of(api):
    return api.app.state.core


def seed(api, timeframe, bars, basis="observed", offset=7200, symbol=None):
    core = core_of(api)
    with core.session_factory() as session:
        for b in bars:
            session.add(Candle(symbol=symbol or core.settings.symbol, timeframe=timeframe, server_time=b.time + offset,
                               open_time=datetime.fromtimestamp(b.time, timezone.utc), offset_seconds=offset,
                               offset_basis=basis, open=b.open, high=b.high, low=b.low, close=b.close,
                               tick_volume=None if b.volume is None else int(b.volume), spread=3, real_volume=None,
                               fetched_at=core.clock()))
        session.commit()


def frames(n=300):
    return {tf: walk(n, seed=i + 1, start=2000.0, step=STEP_SECONDS[tf], spread=5.0, wick=3.0)
            for i, tf in enumerate(FIVE)}


def as_json(value):
    """What a client receives: tuples become lists."""
    return json.loads(json.dumps(value, allow_nan=False))


def strict_json(response):
    """Parsed with NaN and Infinity refused, which a browser would refuse too."""
    def refuse(token):
        raise AssertionError("not valid JSON: %s" % token)
    return json.loads(response.text, parse_constant=refuse)


# ------------------------------------------------------------------ nothing stored
def test_with_nothing_stored_the_answer_is_insufficient_data_and_no_numbers(api):
    r = api.get("/api/analysis/H1")
    assert r.status_code == 200
    assert r.json() == {"symbol": "XAUUSD", "timeframe": "H1", "bars_used": 0, "assumed_offset_bars": 0,
                        "status": "insufficient_data", "warnings": ["no candles stored for this timeframe"],
                        "analysis": None}


def test_the_report_with_nothing_stored_says_so_for_every_timeframe(api):
    body = api.get("/api/analysis/mtf").json()
    assert body["overall"] == {"bias": "insufficient_data", "score": None, "agreement": None, "timeframes_used": []}
    assert body["assessment"]["code"] == "insufficient_data"
    assert body["levels"] is None and body["as_of"] is None and body["aligned"] is False and body["conflicts"] == []
    assert list(body["timeframes"]) == list(FIVE)
    assert all(t["status"] == "insufficient_data" and t["score"] is None for t in body["timeframes"].values())
    assert body["warnings"] == ["%s: no candles stored" % tf for tf in FIVE]
    assert body["setup"]["status"] == "unavailable"
    assert body["data"] == {tf: {"bars": 0, "assumed_offset_bars": 0} for tf in FIVE}


# ------------------------------------------------------------------ one timeframe
def test_a_timeframe_is_the_library_run_on_the_stored_candles(api):
    bars = walk(300, seed=7, start=2000.0, step=3600, spread=5.0, wick=3.0)
    seed(api, "H1", bars)
    r = api.get("/api/analysis/H1")
    assert r.status_code == 200
    body = strict_json(r)
    assert (body["symbol"], body["timeframe"], body["status"], body["bars_used"]) == ("XAUUSD", "H1", "ok", 300)
    assert body["warnings"] == [] and body["assumed_offset_bars"] == 0
    assert body["analysis"] == as_json(analyze(bars, AnalysisConfig(), 3600).at())
    assert body["analysis"]["as_of"] == {"index": 299, "time": bars[-1].time, "close_time": bars[-1].time + 3600}
    assert body["analysis"]["close"] == bars[-1].close


def test_the_limit_picks_the_newest_candles(api):
    bars = walk(300, seed=8, start=2000.0, step=3600, spread=5.0, wick=3.0)
    seed(api, "H1", bars)
    body = api.get("/api/analysis/H1", params={"limit": 100}).json()
    assert body["bars_used"] == 100
    assert body["analysis"] == as_json(analyze(bars[-100:], AnalysisConfig(), 3600).at())
    assert body["analysis"]["as_of"]["time"] == bars[-1].time


def test_too_few_candles_leave_the_slow_indicators_empty_instead_of_guessing(api):
    seed(api, "M5", walk(12, seed=2, start=2000.0, step=300, spread=5.0, wick=3.0))
    a = api.get("/api/analysis/M5").json()["analysis"]
    assert a["bars_used"] == 12
    ind = a["indicators"]
    # 12 candles are enough for a 9-period average and for VWAP, and for nothing slower: RSI(14) needs 15 closes
    assert ind["ema"]["9"] is not None and ind["vwap"]["applicable"] is True and ind["vwap"]["value"] is not None
    assert ind["ema"]["20"] is None and ind["ema"]["50"] is None and ind["ema"]["200"] is None
    assert ind["rsi"] is None and ind["atr"] == {"wilder": None, "sma": None}
    assert ind["macd"]["histogram"] is None and ind["adx"]["adx"] is None and ind["bollinger"]["upper"] is None
    assert ind["stochastic"]["k"] is None


def test_each_timeframe_reads_only_its_own_candles(api):
    seed(api, "H1", walk(60, seed=1, start=2000.0, step=3600))
    seed(api, "H4", walk(60, seed=2, start=3000.0, step=14400))
    h1, h4 = (api.get("/api/analysis/%s" % tf).json()["analysis"] for tf in ("H1", "H4"))
    assert abs(h1["close"] - 2000.0) < 500 and abs(h4["close"] - 3000.0) < 500
    assert api.get("/api/analysis/M15").json()["status"] == "insufficient_data"


def test_candles_of_another_symbol_are_not_used(api):
    seed(api, "H1", walk(60, seed=1, start=2000.0, step=3600), symbol="EURUSD")
    assert api.get("/api/analysis/H1").json()["status"] == "insufficient_data"


def test_candles_with_an_assumed_server_offset_are_flagged(api):
    bars = walk(60, seed=3, start=2000.0, step=3600)
    seed(api, "H1", bars[:10], basis="assumed")
    seed(api, "H1", bars[10:])
    body = api.get("/api/analysis/H1").json()
    assert body["assumed_offset_bars"] == 10
    assert body["warnings"] == ["H1: 10 of 60 candles use an assumed server-time offset, so their times may be shifted"]
    assert body["status"] == "ok"


# ------------------------------------------------------------------ the report
def test_the_report_is_the_library_run_on_the_stored_candles(api):
    data = frames()
    for tf, bars in data.items():
        seed(api, tf, bars)
    r = api.get("/api/analysis/mtf")
    assert r.status_code == 200
    body = strict_json(r)
    expected = as_json(mtf_report(data, AnalysisConfig(), MtfConfig()))
    assert {k: body[k] for k in expected} == expected
    assert body["symbol"] == "XAUUSD" and body["data"] == {tf: {"bars": 300, "assumed_offset_bars": 0} for tf in FIVE}
    assert body["analysis_parameters"] == as_json(__import__("dataclasses").asdict(AnalysisConfig()))
    assert body["overall"]["timeframes_used"] == list(FIVE)


def test_the_configured_weights_are_used(settings, clock):
    data = frames()
    with TestClient(create_app(replace(settings, mtf_weights="D1:3, H1:1"), clock=clock)) as api:
        for tf, bars in data.items():
            seed(api, tf, bars)
        body = api.get("/api/analysis/mtf").json()
    assert body["parameters"]["weights"] == {"D1": 3.0, "H1": 1.0}
    assert list(body["timeframes"]) == ["D1", "H1"]
    s = {tf: t["score"] for tf, t in body["timeframes"].items()}
    assert body["overall"]["score"] == pytest.approx((3 * s["D1"] + s["H1"]) / 4)
    assert body["setup"]["status"] != "unavailable"          # M15 and M5 still feed the setup


def test_the_report_limit_picks_the_newest_candles_of_every_timeframe_and_has_bounds(api):
    data = frames()
    for tf, bars in data.items():
        seed(api, tf, bars)
    body = api.get("/api/analysis/mtf", params={"limit": 120}).json()
    assert body["data"] == {tf: {"bars": 120, "assumed_offset_bars": 0} for tf in FIVE}
    expected = as_json(mtf_report({tf: bars[-120:] for tf, bars in data.items()}, AnalysisConfig(), MtfConfig()))
    assert {k: body[k] for k in expected} == expected
    assert api.get("/api/analysis/mtf", params={"limit": 0}).status_code == 422
    assert api.get("/api/analysis/mtf", params={"limit": 5001}).status_code == 422
    assert api.get("/api/analysis/mtf", params={"limit": 1}).status_code == 200


def test_a_timeframe_that_is_not_stored_is_named_in_the_warnings(api):
    data = frames()
    for tf, bars in data.items():
        if tf != "H4":
            seed(api, tf, bars)
    body = api.get("/api/analysis/mtf").json()
    assert body["warnings"] == ["H4: no candles stored"]
    assert body["timeframes"]["H4"]["status"] == "insufficient_data"
    assert body["overall"]["timeframes_used"] == ["D1", "H1", "M15", "M5"]


def test_assumed_offset_candles_are_flagged_in_the_report(api):
    data = frames()
    for tf, bars in data.items():
        seed(api, tf, bars[:5] if tf == "D1" else bars, basis="assumed" if tf == "D1" else "observed")
        if tf == "D1":
            seed(api, tf, bars[5:])
    body = api.get("/api/analysis/mtf").json()
    assert body["data"]["D1"] == {"bars": 300, "assumed_offset_bars": 5}
    assert "D1: 5 of 300 candles use an assumed server-time offset, so their times may be shifted" in body["warnings"]


def test_previous_day_and_week_levels_come_from_the_stored_daily_candles(api):
    data = frames()
    for tf, bars in data.items():
        seed(api, tf, bars)
    levels = api.get("/api/analysis/mtf").json()["levels"]
    daily = data["D1"]
    assert levels["previous_day_high"] == daily[-1].high and levels["previous_day_low"] == daily[-1].low
    assert levels["day_candle_open"] == daily[-1].time and levels["week_candles"] >= 1


# ------------------------------------------------------------------ refusals
def test_stored_candles_that_fail_validation_are_refused_not_repaired(api):
    good = walk(20, seed=1, start=2000.0, step=3600)
    seed(api, "H1", good)
    core = core_of(api)
    with core.session_factory() as session:
        session.add(Candle(symbol="XAUUSD", timeframe="H1", server_time=T0 + 99 * 3600 + 7200,
                           open_time=datetime.fromtimestamp(T0 + 99 * 3600, timezone.utc), offset_seconds=7200,
                           offset_basis="observed", open=10.0, high=5.0, low=20.0, close=10.0, tick_volume=1,
                           spread=1, real_volume=None, fetched_at=core.clock()))
        session.commit()
    one = api.get("/api/analysis/H1")
    assert one.status_code == 503 and one.json()["state"] == "invalid_candles" and "H1" in one.json()["detail"]
    mtf = api.get("/api/analysis/mtf")
    assert mtf.status_code == 503 and mtf.json()["state"] == "invalid_candles" and "H1" in mtf.json()["detail"]
    assert api.get("/api/analysis/H4").status_code == 200       # other timeframes are unaffected


def test_a_negative_tick_volume_is_refused(api):
    seed(api, "M5", [Bar(T0, 10.0, 11.0, 9.0, 10.0, 5)])
    core = core_of(api)
    with core.session_factory() as session:
        session.add(Candle(symbol="XAUUSD", timeframe="M5", server_time=T0 + 300 + 7200,
                           open_time=datetime.fromtimestamp(T0 + 300, timezone.utc), offset_seconds=7200,
                           offset_basis="observed", open=10.0, high=11.0, low=9.0, close=10.0, tick_volume=-4,
                           spread=1, real_volume=None, fetched_at=core.clock()))
        session.commit()
    assert api.get("/api/analysis/M5").status_code == 503


def test_an_unknown_timeframe_is_a_validation_error_and_mtf_is_not_taken_for_one(api):
    assert api.get("/api/analysis/W1").status_code == 422
    assert api.get("/api/analysis/h1").status_code == 422
    assert api.get("/api/analysis/mtf").status_code == 200
    assert api.get("/api/analysis/H1", params={"limit": 0}).status_code == 422
    assert api.get("/api/analysis/H1", params={"limit": 5001}).status_code == 422
    assert api.get("/api/analysis/mtf", params={"limit": "many"}).status_code == 422


def test_the_endpoints_only_read(api):
    seed(api, "H1", walk(30, seed=1, start=2000.0, step=3600))
    for path in ("/api/analysis/H1", "/api/analysis/mtf"):
        for method in ("post", "put", "patch", "delete"):
            r = getattr(api, method)(path, headers=HEADERS)
            assert r.status_code == 405, (method, path)
    core = core_of(api)
    from sqlalchemy import func, select
    with core.session_factory() as session:
        before = session.scalar(select(func.count()).select_from(Candle))
    api.get("/api/analysis/H1"), api.get("/api/analysis/mtf")
    with core.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Candle)) == before


def test_no_admin_token_is_needed_to_read_an_analysis(api):
    assert api.get("/api/analysis/H1").status_code == 200
    assert api.get("/api/analysis/mtf").status_code == 200


# ------------------------------------------------------------------ consistency with the rest of the system
def test_the_timeframe_lengths_agree_with_the_market_data_layer():
    assert STEP_SECONDS == TIMEFRAME_SECONDS


def test_the_endpoint_accepts_exactly_the_timeframes_the_market_layer_stores():
    assert set(typing.get_args(market_api.Timeframe)) == set(STEP_SECONDS)


def test_the_default_stored_timeframes_cover_every_default_weight():
    from goldterm.config import Settings
    assert set(Settings().candle_timeframes) >= set(MtfConfig().weights) | {"M15", "M5"}


def test_analysis_code_has_no_order_or_trade_vocabulary():
    from pathlib import Path
    banned = ("order_send", "order_check", "submit_order", "place_order", "guard_order_submission", "/v1/orders",
              "kernel", "approve")
    root = Path(__file__).resolve().parents[1] / "goldterm"
    for path in [*(root / "analysis").rglob("*.py"), root / "api" / "analysis.py"]:
        text = path.read_text(encoding="utf-8")
        assert not [w for w in banned if w in text], path


# ------------------------------------------------------------------ the chart overlay
DAY = 86400


def bad_candle(api, timeframe, at):
    core = core_of(api)
    with core.session_factory() as session:
        session.add(Candle(symbol="XAUUSD", timeframe=timeframe, server_time=at + 7200,
                           open_time=datetime.fromtimestamp(at, timezone.utc), offset_seconds=7200,
                           offset_basis="observed", open=10.0, high=5.0, low=20.0, close=10.0, tick_volume=1,
                           spread=1, real_volume=None, fetched_at=core.clock()))
        session.commit()


def test_the_overlay_with_nothing_stored_is_insufficient_data_and_draws_nothing(api):
    r = api.get("/api/analysis/M15/overlay")
    assert r.status_code == 200
    assert r.json() == {"symbol": "XAUUSD", "timeframe": "M15", "bars_used": 0, "assumed_offset_bars": 0,
                        "status": "insufficient_data", "warnings": ["no candles stored for this timeframe"],
                        "overlay": None}


def test_the_overlay_is_the_library_run_on_the_stored_candles_plus_the_daily_levels(api):
    days = walk(40, seed=7, start=2000.0, step=DAY, spread=20.0, wick=10.0)
    chart = walk(300, seed=8, start=2000.0, step=900, spread=5.0, wick=3.0, t0=T0 + 30 * DAY)
    seed(api, "D1", days)
    seed(api, "M15", chart)
    body = strict_json(api.get("/api/analysis/M15/overlay"))
    expected = analyze(chart, AnalysisConfig(), 900).overlay()
    levels = prior_levels(days, chart[-1].time + 900).as_dict()
    assert levels["previous_day_high"] is not None and levels["previous_week_high"] is not None   # both exist here
    expected["levels"] = levels
    assert body["status"] == "ok" and body["warnings"] == [] and body["bars_used"] == 300
    assert body["symbol"] == "XAUUSD" and body["timeframe"] == "M15"
    assert body["overlay"] == as_json(expected)
    snapshot = api.get("/api/analysis/M15").json()["analysis"]["indicators"]["ema"]
    assert {period: values[-1] for period, values in body["overlay"]["ema"].items()} == snapshot


def test_the_overlay_has_no_levels_and_says_so_when_no_daily_candles_are_stored(api):
    seed(api, "H1", walk(60, seed=2, start=2000.0, step=3600))
    body = api.get("/api/analysis/H1/overlay").json()
    assert body["status"] == "ok" and body["overlay"]["levels"] is None
    assert body["warnings"] == ["D1: no candles stored, so there are no previous day or week levels"]


def test_the_overlay_names_candles_whose_offset_was_assumed_on_either_timeframe(api):
    seed(api, "H1", walk(30, seed=2, start=2000.0, step=3600), basis="assumed")
    seed(api, "D1", walk(5, seed=3, start=2000.0, step=DAY), basis="assumed")
    body = api.get("/api/analysis/H1/overlay").json()
    assert body["assumed_offset_bars"] == 30
    assert any(w.startswith("H1: 30 of 30 candles use an assumed") for w in body["warnings"])
    assert any(w.startswith("D1: 5 of 5 candles use an assumed") for w in body["warnings"])


def test_the_overlay_refuses_invalid_stored_candles_of_the_chart_or_the_daily_timeframe(api):
    seed(api, "H1", walk(20, seed=1, start=2000.0, step=3600))
    seed(api, "D1", walk(10, seed=2, start=2000.0, step=DAY))
    assert api.get("/api/analysis/H1/overlay").status_code == 200
    bad_candle(api, "D1", T0 + 99 * DAY)
    daily = api.get("/api/analysis/H1/overlay")
    assert daily.status_code == 503 and daily.json()["state"] == "invalid_candles" and "D1" in daily.json()["detail"]
    bad_candle(api, "H1", T0 + 99 * 3600)
    chart = api.get("/api/analysis/H1/overlay")
    assert chart.status_code == 503 and chart.json()["state"] == "invalid_candles" and "H1" in chart.json()["detail"]


def test_the_overlay_limit_has_bounds_and_picks_the_newest_candles(api):
    bars = walk(120, seed=4, start=2000.0, step=3600)
    seed(api, "H1", bars)
    assert api.get("/api/analysis/H1/overlay?limit=0").status_code == 422
    assert api.get("/api/analysis/H1/overlay?limit=5001").status_code == 422
    assert api.get("/api/analysis/mtf/overlay").status_code == 422          # mtf is not a timeframe
    one = api.get("/api/analysis/H1/overlay?limit=1").json()["overlay"]
    assert one["times"] == [bars[-1].time] and one["swings"] == [] and one["breaks"] == [] and one["sweeps"] == []
    assert all(values == [None] for values in one["ema"].values())
    ten = api.get("/api/analysis/H1/overlay?limit=10").json()
    assert ten["bars_used"] == 10 and ten["overlay"]["times"] == [b.time for b in bars[-10:]]


def test_the_overlay_reads_enough_daily_candles_whatever_the_limit_is(api):
    days = walk(40, seed=7, start=2000.0, step=DAY, spread=20.0, wick=10.0)
    chart = walk(20, seed=8, start=2000.0, step=3600, t0=T0 + 30 * DAY)
    seed(api, "D1", days)
    seed(api, "H1", chart)
    body = api.get("/api/analysis/H1/overlay?limit=5").json()
    levels = prior_levels(days, chart[-1].time + 3600).as_dict()
    assert body["bars_used"] == 5 and levels["previous_week_high"] is not None
    assert body["overlay"]["levels"] == as_json(levels)
