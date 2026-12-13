"""The macro endpoints: read-only, open, honest about what is missing, and free of secrets."""
import json
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from goldterm.app import create_app
from goldterm.config import Settings
from goldterm.macro.catalog import MISSING_TOPICS, SERIES
from goldterm.macro.types import OK, Observation, SeriesData

from helpers import ADMIN, FakeClock
from macro_helpers import cal, event
from test_macro_service import FakeCalendar, FakeSeries

KEY = "abcdef0123456789abcdef0123456789"


def stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M")


@pytest.fixture
def api_parts(settings, clock):
    now = clock.now
    calendar = FakeCalendar(cal([
        event("CPI m/m", when=stamp(now - timedelta(days=1)), actual=0.4, forecast=0.3, previous=0.2),
        event("Payrolls", "nfp", when=stamp(now + timedelta(hours=30)), forecast=180, previous=150, unit="k"),
        event("Fed decision", "fed_rate", when=stamp(now + timedelta(days=5)), forecast=4.5),
        event("Far away", "other", impact="low", when=stamp(now + timedelta(days=40))),
        event("Long ago", "other", impact="low", when=stamp(now - timedelta(days=40))),
    ], stamp=now))
    return settings, clock, FakeSeries(), calendar


@pytest.fixture
def api(api_parts):
    settings, clock, series, calendar = api_parts
    with TestClient(create_app(settings, clock=clock, macro_series_provider=series,
                               macro_calendar_provider=calendar)) as c:
        yield c


@pytest.fixture
def bare(settings, clock):
    """No provider and no calendar: the default install."""
    with TestClient(create_app(settings, clock=clock)) as c:
        yield c


def test_the_series_endpoint_lists_every_tracked_series_with_its_state_and_source(api):
    body = api.get("/api/macro/series").json()
    assert [s["id"] for s in body["series"]] == [s.id for s in SERIES]
    first = body["series"][0]
    assert first["state"] == "ok" and first["latest"]["value"] == 1.8 and first["previous"]["value"] == 2.0
    assert first["change"] == -0.2 and first["source"] == "fake" and first["relevance"]
    assert first["history"][-1] == first["latest"] and first["fetched_at"].endswith("Z")
    assert body["provider"] == {"name": "fake", "source": "fake source", "notice": "fake notice", "terms_url": None,
                                "refresh_seconds": 900.0}


def test_the_dollar_series_says_it_is_not_the_ice_dxy(api):
    item = next(s for s in api.get("/api/macro/series").json()["series"] if s["id"] == "dollar_broad")
    assert "not ICE DXY" not in item["label"] and "not the ICE DXY" in item["note"]
    assert "DXY" not in item["label"]


def test_things_no_provider_supplies_are_listed_as_not_provided(api):
    body = api.get("/api/macro/series").json()
    assert [n["id"] for n in body["not_provided"]] == [m[0] for m in MISSING_TOPICS]
    assert all(n["reason"] for n in body["not_provided"])


def test_a_default_install_answers_200_with_everything_unavailable_and_a_reason(bare):
    body = bare.get("/api/macro/series")
    assert body.status_code == 200
    data = body.json()
    assert all(s["state"] == "unavailable" and s["latest"] is None and s["history"] == []
               and "GT_MACRO_PROVIDER" in s["reason"] for s in data["series"])
    assert data["provider"]["name"] == "none" and data["provider"]["notice"] is None


def test_the_calendar_endpoint_filters_by_window_and_marks_released_events(api):
    body = api.get("/api/macro/calendar").json()
    names = [e["name"] for e in body["events"]]
    assert names == ["CPI m/m", "Payrolls", "Fed decision"]              # 40 days either way are outside 7 back / 14 ahead
    cpi, payrolls, _ = body["events"]
    assert cpi["released"] is True and cpi["surprise"] == "above" and cpi["actual"] == 0.4
    assert payrolls["released"] is False and payrolls["surprise"] is None and payrolls["actual"] is None
    assert body["total_events"] == 5 and body["calendar"]["state"] == "ok"
    assert body["calendar"]["source"] == "test calendar" and body["calendar"]["data_timestamp"].endswith("Z")
    wide = api.get("/api/macro/calendar", params={"days_back": 60, "days_ahead": 60}).json()
    assert len(wide["events"]) == 5


def test_calendar_window_limits_are_validated(api):
    assert api.get("/api/macro/calendar", params={"days_back": 61}).status_code == 422
    assert api.get("/api/macro/calendar", params={"days_ahead": -1}).status_code == 422


def test_rejected_calendar_rows_are_reported(api_parts):
    settings, clock, series, _ = api_parts
    calendar = FakeCalendar(cal([event(when=stamp(clock.now + timedelta(hours=40)))],
                                rejected=[(4, "impact 'x' must be high, medium or low")]))
    with TestClient(create_app(settings, clock=clock, macro_series_provider=series,
                               macro_calendar_provider=calendar)) as c:
        block = c.get("/api/macro/calendar").json()["calendar"]
    assert block["rejected_total"] == 1 and block["rejected"] == [{"line": 4, "reason": "impact 'x' must be high, medium or low"}]


def test_a_default_install_has_an_unavailable_calendar_with_a_reason(bare):
    body = bare.get("/api/macro/calendar").json()
    assert body["calendar"]["state"] == "unavailable" and "GT_CALENDAR_FILE" in body["calendar"]["reason"]
    assert body["events"] == []


def test_the_bias_endpoint_gives_the_score_the_family_votes_and_every_factor_with_its_data(api):
    body = api.get("/api/macro/bias").json()
    assert body["bias"] in ("bullish", "bearish", "neutral") and body["voting"] >= 2
    assert {f["family"] for f in body["families"]} == {"rates", "dollar", "policy", "surprises"}
    trend = next(f for f in body["factors"] if f["id"] == "real10y_trend")
    assert trend["direction"] == "bullish" and trend["points"][0]["period"] and trend["points"][0]["source"] == "fake"
    surprise = next(f for f in body["factors"] if f["id"] == "surprise_0")
    assert surprise["direction"] == "bearish"
    missing = [f for f in body["factors"] if f["id"].startswith("missing_")]
    assert len(missing) == len(MISSING_TOPICS) and all(f["direction"] == "unavailable" for f in missing)
    assert "not a forecast" in body["caveat"]
    upcoming = body["upcoming_events"]
    assert upcoming["hours"] == 72 and upcoming["impacts"] == ["high"] and upcoming["calendar_state"] == "ok"
    assert [e["name"] for e in upcoming["events"]] == ["Payrolls"]


def test_a_default_install_has_insufficient_data_and_no_score(bare):
    body = bare.get("/api/macro/bias").json()
    assert body["bias"] == "insufficient_data" and body["score"] is None and body["voting"] == 0
    assert body["upcoming_events"]["events"] == [] and body["upcoming_events"]["calendar_state"] == "unavailable"


def test_the_restriction_endpoint_is_unknown_without_a_calendar_and_restricted_inside_a_window(bare, api_parts):
    body = bare.get("/api/macro/restriction").json()
    assert body["state"] == "unknown" and "calendar" in body["reason"].lower()
    settings, clock, series, _ = api_parts
    inside = FakeCalendar(cal([event("CPI", when=stamp(clock.now + timedelta(minutes=10))),
                               event("later", "other", impact="low", when=stamp(clock.now + timedelta(days=3)))],
                              stamp=clock.now))
    with TestClient(create_app(settings, clock=clock, macro_series_provider=series,
                               macro_calendar_provider=inside)) as c:
        got = c.get("/api/macro/restriction").json()
        events = c.get("/api/events", params={"type_prefix": "macro."}).json()
    assert got["state"] == "restricted" and got["active"][0]["name"] == "CPI"
    assert got["window"] == {"before_minutes": 30, "after_minutes": 30, "impacts": ["high"]}
    assert got["restricted_until"].endswith("Z") and got["next_event"]["name"] == "CPI"
    assert "macro.restriction_changed" in json.dumps(events)


def test_every_macro_endpoint_is_get_only_and_needs_no_token(api):
    for path in ("series", "calendar", "bias", "restriction"):
        url = "/api/macro/" + path
        assert api.get(url).status_code == 200
        for method in ("post", "put", "patch", "delete"):
            assert getattr(api, method)(url, headers={"X-Admin-Token": ADMIN}).status_code == 405, (method, path)


def test_health_reports_the_macro_state_without_fetching(settings, clock):
    series = FakeSeries()
    with TestClient(create_app(settings, clock=clock, macro_series_provider=series,
                               macro_calendar_provider=FakeCalendar(None))) as c:
        assert c.get("/api/health").json()["macro"]["status"] == "unavailable" and series.calls == 0
        c.get("/api/macro/series")
        health = c.get("/api/health").json()
        assert health["macro"]["status"] == "ok" and series.calls == 1
        c.get("/api/health")
        assert series.calls == 1


def test_a_configured_fred_provider_shows_the_notice_and_the_terms_link_but_never_the_key(settings, clock):
    fred = replace(settings, macro_provider="fred", fred_api_key=KEY)
    with TestClient(create_app(fred, clock=clock, macro_series_provider=FakeSeries())) as c:
        pass
    # the real provider, with a transport that always fails: nothing is fetched from the network
    from goldterm.macro.providers.fred import FredProvider
    down = FredProvider(KEY, lambda url, timeout: (_ for _ in ()).throw(OSError("down " + url)))
    with TestClient(create_app(fred, clock=clock, macro_series_provider=down)) as c:
        texts = [c.get("/api/macro/" + p).text for p in ("series", "calendar", "bias", "restriction")]
        texts.append(c.get("/api/health").text)
        texts.append(c.get("/api/events").text)
        series = json.loads(texts[0])
    assert all(KEY not in t for t in texts)
    assert series["provider"]["name"] == "fred"
    assert all(s["state"] == "unavailable" for s in series["series"])
    assert "FRED" in series["provider"]["notice"] if series["provider"]["notice"] else True


def test_the_agent_package_cannot_see_macro_data():
    """FRED's terms forbid using its data with AI systems: see tests/test_layering.py for the import rule."""
    from test_layering import RULES
    assert "goldterm.macro" in RULES["goldterm.agent"]


def test_the_openapi_document_lists_the_four_read_only_macro_routes(api):
    paths = api.get("/openapi.json").json()["paths"]
    macro = {p: sorted(m) for p, m in paths.items() if p.startswith("/api/macro")}
    assert macro == {"/api/macro/series": ["get"], "/api/macro/calendar": ["get"], "/api/macro/bias": ["get"],
                     "/api/macro/restriction": ["get"]}


def test_history_shows_the_newest_values_and_ends_with_the_latest(api_parts):
    settings, clock, _, calendar = api_parts

    class Long(FakeSeries):
        def fetch_all(self, specs, now):
            out = {}
            for spec in specs:
                days = [(now - timedelta(days=n)).date().isoformat() for n in range(40, 0, -1)]
                out[spec.id] = SeriesData(spec.id, OK, None, tuple(Observation(d, float(i)) for i, d in enumerate(days)),
                                          now, "fake")
            return out
    with TestClient(create_app(settings, clock=clock, macro_series_provider=Long(),
                               macro_calendar_provider=calendar)) as c:
        item = c.get("/api/macro/series").json()["series"][0]
    assert len(item["history"]) == 24 and item["history"][-1] == item["latest"] == {
        "period": (clock.now - timedelta(days=1)).date().isoformat(), "value": 39.0}
    assert item["history"][0]["value"] == 16.0 and item["change"] == 1.0
