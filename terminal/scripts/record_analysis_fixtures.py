#!/usr/bin/env python3
"""Records replies of the analysis endpoints for the dashboard's tests.

The replies come from the real backend code (goldterm.app, run in this process) answering from a database that holds
candles this script writes. THE CANDLES ARE SYNTHETIC (a seeded random walk), NOT BROKER DATA. What is recorded is
therefore the real shape and the real arithmetic of the backend, on made-up prices. The dashboard's tests parse these
files with the same strict parsers the dashboard uses, so a change in the backend's replies that the dashboard cannot
read shows up as a failed test once this file is recorded again.

  python3 terminal/scripts/record_analysis_fixtures.py            write terminal/frontend/tests/analysisReplies.json
  python3 terminal/scripts/record_analysis_fixtures.py --check    fail if the saved file is out of date

The output is the same on every run: the walks are seeded and nothing in it depends on the clock.
"""
from __future__ import annotations

import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]
OUT = ROOT / "frontend" / "tests" / "analysisReplies.json"

from fastapi.testclient import TestClient  # noqa: E402

from analysis_helpers import T0, walk  # noqa: E402
from goldterm.analysis import STEP_SECONDS  # noqa: E402
from goldterm.app import create_app  # noqa: E402
from goldterm.config import Settings  # noqa: E402
from goldterm.db.models import Candle  # noqa: E402
from helpers import ADMIN, FakeClock  # noqa: E402

DAY = 86400
END = T0 + 150 * DAY            # every timeframe ends here, so the daily levels and the chart agree
SYMBOL = "XAUUSD"
FIVE = ("D1", "H4", "H1", "M15", "M5")


def series(timeframe: str, n: int, seed: int):
    step = STEP_SECONDS[timeframe]
    return walk(n, seed=seed, start=2000.0, step=step, t0=END - n * step, spread=0.004 * 2000.0 * (step / 900) ** 0.5,
                wick=0.002 * 2000.0 * (step / 900) ** 0.5)


def store(core, timeframe: str, bars, basis: str = "observed", offset: int = 7200) -> None:
    with core.session_factory() as session:
        for b in bars:
            session.add(Candle(symbol=SYMBOL, timeframe=timeframe, server_time=b.time + offset,
                               open_time=datetime.fromtimestamp(b.time, timezone.utc), offset_seconds=offset,
                               offset_basis=basis, open=b.open, high=b.high, low=b.low, close=b.close,
                               tick_volume=None if b.volume is None else int(b.volume), spread=3, real_volume=None,
                               fetched_at=core.clock()))
        session.commit()


def record() -> dict:
    out: dict = {"_about": "Replies of the real backend code on SYNTHETIC candles (a seeded random walk). Not broker data. "
                           "Written by scripts/record_analysis_fixtures.py; do not edit by hand."}
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(database_url="sqlite:///%s/fixtures.db" % tmp, admin_token=ADMIN, ws_heartbeat_seconds=0.2)

        def fresh():
            return TestClient(create_app(settings, clock=FakeClock()))

        with fresh() as api:
            for url, name in (("/api/analysis/M15", "analysis_empty"), ("/api/analysis/mtf", "mtf_empty"),
                              ("/api/analysis/M15/overlay", "overlay_empty")):
                out[name] = api.get(url).json()
            core = api.app.state.core
            store(core, "M15", series("M15", 12, 21))
            out["analysis_warmup"] = api.get("/api/analysis/M15").json()
            out["overlay_warmup"] = api.get("/api/analysis/M15/overlay").json()
            store(core, "H1", series("H1", 20, 22))
            out["mtf_partial"] = api.get("/api/analysis/mtf").json()

        # a second database, so the first reply's candles do not leak into the full ones
        settings = Settings(database_url="sqlite:///%s/full.db" % tmp, admin_token=ADMIN, ws_heartbeat_seconds=0.2)
        with fresh() as api:
            core = api.app.state.core
            for i, tf in enumerate(FIVE):
                store(core, tf, series(tf, 150, 30 + i))
            out["analysis_M15"] = api.get("/api/analysis/M15?limit=150").json()
            out["overlay_M15"] = api.get("/api/analysis/M15/overlay?limit=150").json()
            out["mtf"] = api.get("/api/analysis/mtf?limit=150").json()
    return out


def main(argv) -> int:
    text = json.dumps(record(), indent=1) + "\n"
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("%s is out of date: run python3 terminal/scripts/record_analysis_fixtures.py" % OUT.name)
            return 1
        print("%s is up to date" % OUT.name)
        return 0
    OUT.write_text(text, encoding="utf-8")
    print("wrote %s (%d bytes)" % (OUT, len(text)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
