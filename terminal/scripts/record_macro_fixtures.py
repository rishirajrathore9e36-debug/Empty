#!/usr/bin/env python3
"""Records replies of the macro endpoints for the dashboard's tests.

The replies come from the real backend code (goldterm.app, run in this process) answering from providers that
return HAND-WRITTEN, SYNTHETIC numbers: nothing here comes from FRED, a calendar service or any other real source.
What is recorded is therefore the real shape and the real arithmetic of the backend on made-up data. The dashboard's
tests parse these files with the same strict parsers the dashboard uses, so a change in the backend's replies that the
dashboard cannot read shows up as a failed test once this file is recorded again.

  python3 terminal/scripts/record_macro_fixtures.py            write terminal/frontend/tests/macroReplies.json
  python3 terminal/scripts/record_macro_fixtures.py --check    fail if the saved file is out of date

The output is the same on every run: the clock is fixed and the data is written out below.
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]
OUT = ROOT / "frontend" / "tests" / "macroReplies.json"

from fastapi.testclient import TestClient  # noqa: E402

from goldterm.app import create_app  # noqa: E402
from goldterm.config import Settings  # noqa: E402
from goldterm.macro.catalog import SERIES  # noqa: E402
from goldterm.macro.types import OK, Observation, SeriesData, unavailable  # noqa: E402
from helpers import ADMIN, FakeClock  # noqa: E402
from macro_helpers import cal, event  # noqa: E402

# the day each series' two comparison points fall on, and their SYNTHETIC values (earlier, latest)
VALUES = {
    "us2y": (4.10, 3.95), "us10y": (4.30, 4.20), "real10y": (1.95, 1.80), "dollar_broad": (122.0, 120.5),
    "vix": (16.2, 18.4), "fed_target_upper": (4.75, 4.50), "cpi": (318.2, 319.0), "core_cpi": (324.1, 324.9),
    "ppi": (146.0, 146.3), "nfp": (159100.0, 159250.0), "unemployment": (4.2, 4.3), "gdp": (23200.0, 23310.0),
}
SECONDARY = {"cpi", "core_cpi", "ppi", "nfp", "unemployment", "gdp"}


class Synthetic:
    """Stands in for a data provider. The numbers are made up."""

    name = "fred"
    source = "SYNTHETIC test data (not FRED)"
    notice = "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis."

    def __init__(self, missing=(), stale=()):
        self.missing, self.stale = set(missing), set(stale)

    def fetch_all(self, specs, now):
        out = {}
        for spec in specs:
            if spec.id in self.missing:
                out[spec.id] = unavailable(spec.id, "SYNTHETIC: this series was left out on purpose", self.source, now)
                continue
            earlier, latest = VALUES[spec.id]
            gap = 62 if spec.id in SECONDARY else 95 if spec.id == "fed_target_upper" else 31
            newest = 100 if spec.id in self.stale else (35 if spec.id in SECONDARY else 1)
            rows = (Observation((now - timedelta(days=newest + gap)).date().isoformat(), earlier),
                    Observation((now - timedelta(days=newest)).date().isoformat(), latest))
            data = SeriesData(spec.id, OK, None, rows, now, self.source, "https://example.invalid/series/" + spec.id)
            if spec.id in self.stale:
                data = SeriesData(spec.id, "stale", "SYNTHETIC: the newest value is %d days old" % newest, rows, now,
                                  self.source, data.source_url)
            out[spec.id] = data
        return out


class Calendar:
    name = "file"

    def __init__(self, data):
        self.data = data

    def load(self, now):
        return self.data


def synthetic(calendar):
    return replace(calendar, source="SYNTHETIC calendar file (not a real calendar)")


def stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M")


def calendar_for(now):
    return synthetic(cal([
        event("CPI m/m", "cpi", stamp(now - timedelta(days=2)), "high", 0.4, 0.3, 0.2, "% m/m"),
        event("Unemployment rate", "unemployment", stamp(now - timedelta(days=1)), "high", 4.2, 4.3, 4.3, "%"),
        event("Retail sales m/m", "other", stamp(now - timedelta(hours=5)), "medium", None, 0.2, 0.1, "% m/m"),
        event("Nonfarm payrolls", "nfp", stamp(now + timedelta(hours=30)), "high", None, 180, 150, "thousand"),
        event("Fed rate decision", "fed_rate", stamp(now + timedelta(days=5)), "high", None, 4.5, 4.5, "%"),
        event("Housing starts", "other", stamp(now + timedelta(days=6)), "low", None, 1.3, 1.2, "million"),
    ], stamp=now))


def record() -> dict:
    out: dict = {"_about": "Replies of the real backend code on SYNTHETIC macro data (hand-written numbers). Not FRED data and "
                           "not a real calendar. Written by scripts/record_macro_fixtures.py; do not edit by hand."}
    with tempfile.TemporaryDirectory() as tmp:
        def app(name, **kw):
            settings = Settings(database_url="sqlite:///%s/%s.db" % (tmp, name), admin_token=ADMIN, ws_heartbeat_seconds=0.2)
            return TestClient(create_app(settings, clock=kw.pop("clock", FakeClock()), **kw))

        def grab(api, prefix):
            return {key: api.get("/api/macro/" + path).json()
                    for key, path in ((prefix + "series", "series"), (prefix + "calendar", "calendar"),
                                      (prefix + "bias", "bias"), (prefix + "restriction", "restriction"))}

        with app("default") as api:                     # a fresh install: no provider, no calendar
            out.update(grab(api, "none_"))
        clock = FakeClock()
        with app("working", clock=clock, macro_series_provider=Synthetic(),
                 macro_calendar_provider=Calendar(calendar_for(clock.now))) as api:
            out.update(grab(api, "working_"))
        clock = FakeClock()
        inside = FakeClock()
        inside.now = clock.now
        with app("window", clock=inside, macro_series_provider=Synthetic(),
                 macro_calendar_provider=Calendar(calendar_for(clock.now + timedelta(days=0)))) as api:
            inside.advance(30 * 3600 - 10 * 60)         # ten minutes before the payrolls release
            out["window_restriction"] = api.get("/api/macro/restriction").json()
        clock = FakeClock()
        old = synthetic(cal([event("CPI m/m", "cpi", stamp(clock.now - timedelta(days=12)), "high", 0.4, 0.3, 0.2, "% m/m")],
                  state="stale", reason="the file was last written 12 days ago (the limit is 7)",
                  rejected=[(7, "impact 'huge' must be high, medium or low"), (9, "release_time_utc '2026-12-10 13:30' has no time zone: add Z for UTC or an offset like +05:30")],
                  stamp=clock.now - timedelta(days=12)))
        with app("partial", clock=clock, macro_series_provider=Synthetic(missing=("us2y", "ppi"), stale=("vix",)),
                 macro_calendar_provider=Calendar(old)) as api:
            out.update(grab(api, "partial_"))
    return out


def main(argv) -> int:
    text = json.dumps(record(), indent=1) + "\n"
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("%s is out of date: run python3 terminal/scripts/record_macro_fixtures.py" % OUT.name)
            return 1
        print("%s is up to date" % OUT.name)
        return 0
    OUT.write_text(text, encoding="utf-8")
    print("wrote %s (%d bytes)" % (OUT, len(text)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
