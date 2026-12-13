"""End to end check of the dashboard in a REAL browser (Chromium) against REAL backend and bridge processes.

Usage: python3 terminal/scripts/smoke_dashboard.py [screenshot_dir]
Needs: the built dashboard (cd terminal/frontend && npm run build), the backend dev extras
(pip install -e "terminal/backend[dev,ws]") and Playwright with Chromium.

Starts the real backend (serving terminal/frontend/dist) and the real gt_bridge.py. The bridge talks to the
MT5 TEST DOUBLE (scripts/fake_mt5_bridge.py): every price is FAKE and constant, because this machine has no
MetaTrader 5. So this proves the dashboard shows what the backend reports and reacts when the connection
drops. It does NOT prove anything about a real terminal, a real broker or real prices.
"""
import json
import os
import pathlib
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"
DIST = HERE.parent / "frontend" / "dist"
KEY = "smoke-bridge-key-0123456789abcdefghijk"
TOKEN = "smoke-admin-token-0123456789"
results = []


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


BRIDGE_PORT, API_PORT = free_port(), free_port()
BASE = "http://127.0.0.1:%d" % API_PORT


def check(name, ok, detail=""):
    results.append(bool(ok))
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("   [" + str(detail)[:300] + "]") if detail and not ok else ""), flush=True)


def http(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Content-Type": "application/json"})
    if token:
        req.add_header("X-Admin-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def wait_for(predicate, timeout, step=0.25):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


def start_bridge(tmp, name):
    env = dict(os.environ, GT_BRIDGE_READ_KEY=KEY, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.Popen([sys.executable, "-B", str(HERE / "fake_mt5_bridge.py"), "--host", "127.0.0.1", "--port",
                             str(BRIDGE_PORT), "--symbols", "XAUUSD-VIP"], env=env, stdout=open(os.path.join(tmp, name), "w"),
                            stderr=subprocess.STDOUT)


def start_backend(tmp):
    env = dict(os.environ, PYTHONPATH=str(BACKEND), PYTHONDONTWRITEBYTECODE="1",
               GT_DATABASE_URL="sqlite:///%s/dash.db" % tmp, GT_ADMIN_TOKEN=TOKEN, GT_FRONTEND_DIR=str(DIST),
               GT_ALLOWED_ORIGINS=BASE, GT_BRIDGE_URL="http://127.0.0.1:%d" % BRIDGE_PORT, GT_BRIDGE_READ_KEY=KEY,
               GT_CALENDAR_FILE=os.path.join(tmp, "calendar.csv"),
               GT_SYMBOL="XAUUSD-VIP", GT_MARKET_POLL_SECONDS="1", GT_CANDLE_SYNC_SECONDS="2",
               GT_CANDLE_TIMEFRAMES="M1,M5", GT_CANDLE_BACKFILL="60", GT_BRIDGE_TIMEOUT_SECONDS="2")
    return subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "goldterm.app:create_app", "--factory", "--host", "127.0.0.1",
                             "--port", str(API_PORT), "--log-level", "warning"], cwd=BACKEND, env=env,
                            stdout=open(os.path.join(tmp, "backend.log"), "w"), stderr=subprocess.STDOUT)


def write_calendar(path):
    """A SYNTHETIC economic calendar for the Macro page: made-up releases, times relative to now, written in the format
    the backend reads (terminal/docs/macro.md). The names say synthetic. One release is ten minutes away, so the news
    restriction is in force. No macro data provider is configured in this run, so the series stay unavailable."""
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc).replace(microsecond=0)
    rows = [("CPI m/m (synthetic)", "cpi", "high", now - timedelta(hours=26), "0.4", "0.3", "0.2", "% m/m"),
            ("SYNTHETIC release (smoke test)", "other", "high", now + timedelta(minutes=10), "", "1", "0.9", "index"),
            ("Nonfarm payrolls (synthetic)", "nfp", "high", now + timedelta(hours=30), "", "180", "150", "thousand"),
            ("Fed rate decision (synthetic)", "fed_rate", "high", now + timedelta(days=3), "", "4.5", "4.5", "%")]
    with open(path, "w", encoding="utf-8") as f:
        f.write("release_time_utc,name,category,impact,actual,forecast,previous,unit,country\n")
        for name, cat, impact, when, actual, forecast, previous, unit in rows:
            f.write("%s,%s,%s,%s,%s,%s,%s,%s,US\n" % (when.strftime("%Y-%m-%dT%H:%M:%SZ"), name, cat, impact, actual, forecast, previous, unit))


def stop(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()


DAY = 86400
# (seconds per candle, seed, spread, wick) of the SYNTHETIC candles written into the throw-away database. The daily
# walk is calm, so the previous day's and week's levels land inside the price range the M15 chart shows.
SYNTHETIC = {"D1": (DAY, 14, 4.0, 2.0), "H4": (14400, 12, 8.0, 4.0), "H1": (3600, 13, 8.0, 4.0), "M15": (900, 14, 8.0, 4.0)}
SYNTHETIC_BARS = 150


def synthetic_bars(timeframe, seeds=None):
    """The bars of one synthetic series, oldest first. A seeded random walk: NOT broker data."""
    sys.path[:0] = [str(BACKEND), str(BACKEND / "tests")]
    from analysis_helpers import T0, walk
    step, seed, spread, wick = (seeds or SYNTHETIC)[timeframe]
    return walk(SYNTHETIC_BARS, seed=seed, start=2000.0, step=step, t0=T0 + 150 * DAY - SYNTHETIC_BARS * step, spread=spread, wick=wick)


def seed_synthetic_candles(db_path, symbol="XAUUSD-VIP", seeds=None):
    """Writes SYNTHETIC candles (a seeded random walk, NOT broker data) for the timeframes the fake bridge does not
    supply, into the throw-away smoke database. The flat prices of the MT5 test double have no swings, breaks or
    levels, so without these the chart's analysis overlay would have nothing to draw. The backend analyses them
    exactly as it would stored broker candles; nothing in the product ever creates prices."""
    sys.path[:0] = [str(BACKEND)]
    from datetime import datetime, timezone

    from goldterm.db import Candle, init_db, make_engine, make_session_factory

    offset = 7200
    engine = make_engine("sqlite:///%s" % db_path)
    init_db(engine)
    now = datetime.now(timezone.utc)
    with make_session_factory(engine)() as session:
        for timeframe in SYNTHETIC:
            for b in synthetic_bars(timeframe, seeds):
                session.add(Candle(symbol=symbol, timeframe=timeframe, server_time=b.time + offset,
                                   open_time=datetime.fromtimestamp(b.time, timezone.utc), offset_seconds=offset,
                                   offset_basis="observed", open=b.open, high=b.high, low=b.low, close=b.close,
                                   tick_volume=int(b.volume), spread=3, real_volume=None, fetched_at=now))
        session.commit()
    engine.dispose()


# What the chart's own canvases hold, counted by colour: the number of opaque pixels within a few units of each colour.
# The colours are the ones the dashboard draws its analysis in (src/lib/overlay.ts). The chart's own chrome and
# candles do not use the first four, so for those a count above zero means the overlay was drawn. The others are
# shared with the candles, the axis text or the bid line, so they are compared with a count taken before drawing.
EMA9, EMA20, SWEEP, DAYLINE = "#6cb6ff", "#b392f0", "#e0a458", "#c9a96e"
SWING, UP, DOWN, RANGELINE = "#8392a3", "#35b89c", "#e2645d", "#5a6878"
PIXELS_JS = """(colors) => {
  const counts = Object.fromEntries(colors.map((c) => [c, 0]));
  const targets = colors.map((c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)));
  for (const canvas of document.querySelectorAll('[data-testid=price-chart] canvas')) {
    const ctx = canvas.getContext('2d');
    if (!ctx || !canvas.width || !canvas.height) continue;
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    for (let i = 0; i < data.length; i += 4) {
      if (data[i + 3] < 200) continue;
      for (let k = 0; k < targets.length; k++) {
        const t = targets[k];
        if (Math.abs(data[i] - t[0]) <= 6 && Math.abs(data[i + 1] - t[1]) <= 6 && Math.abs(data[i + 2] - t[2]) <= 6) counts[colors[k]]++;
      }
    }
  }
  return counts;
}"""
# For a kind whose colours are shared with the candles (breaks): how many pixels differ from a snapshot taken before.
SNAPSHOT_JS = """() => {
  window.__before = [...document.querySelectorAll('[data-testid=price-chart] canvas')].map((c) => {
    const x = c.getContext('2d');
    return x && c.width && c.height ? x.getImageData(0, 0, c.width, c.height).data : null;
  });
}"""
CHANGED_JS = """() => {
  let changed = 0;
  [...document.querySelectorAll('[data-testid=price-chart] canvas')].forEach((c, k) => {
    const before = window.__before && window.__before[k];
    const x = c.getContext('2d');
    if (!before || !x || !c.width || !c.height) return;
    const now = x.getImageData(0, 0, c.width, c.height).data;
    if (now.length !== before.length) return;
    for (let i = 0; i < now.length; i += 4) {
      if (now[i] !== before[i] || now[i + 1] !== before[i + 1] || now[i + 2] !== before[i + 2] || now[i + 3] !== before[i + 3]) changed++;
    }
  });
  return changed;
}"""
KINDS = ["Moving averages (EMA)", "Swing highs and lows", "Structure breaks (BOS, CHoCH)",
         "Liquidity sweeps and equal highs and lows", "Dealing range", "Previous day and week high and low"]


def near(text, expected, tolerance):
    """True when the number shown in `text` is `expected` to within `tolerance`. A value the backend could not
    compute (None) must be shown in words, never as a number."""
    if expected is None:
        return text == "Not enough candles yet"
    try:
        return abs(float(text) - expected) <= tolerance
    except ValueError:
        return False


def text_of(locator):
    try:
        return locator.inner_text(timeout=1000)
    except Exception:
        return "(not found)"


def go(page, label):
    page.get_by_role("navigation", name="Pages").get_by_role("link", name=label, exact=True).click()


def main():
    if not (DIST / "index.html").is_file():
        print("The dashboard is not built. Run: cd terminal/frontend && npm install && npm run build")
        return 2
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright for Python is not installed.")
        return 2
    shots = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(tempfile.mkdtemp(prefix="gt-shots-"))
    shots.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="gt-dash-")
    bridge, backend = start_bridge(tmp, "bridge.log"), None
    try:
        # Candles for the timeframes the MT5 test double does not supply: SYNTHETIC, see seed_synthetic_candles.
        write_calendar(os.path.join(tmp, "calendar.csv"))
        seed_synthetic_candles(os.path.join(tmp, "dash.db"))
        print("seeded SYNTHETIC D1, H4, H1 and M15 candles (a seeded random walk, not broker data)", flush=True)
        backend = start_backend(tmp)
        up = wait_for(lambda: http("GET", "/api/health")[1]["market_data"]["status"] == "ok", 40)
        check("backend and bridge are up and ticks are fresh", up, http("GET", "/api/health")[1] if up is False else "")
        have = wait_for(lambda: http("GET", "/api/market/candles?timeframe=M1&limit=600")[1]["count"] > 0, 30)
        check("candles are stored", have)
        api_candles = http("GET", "/api/market/candles?timeframe=M1&limit=600")[1]["count"]

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors, healthy = [], [True]
            page.on("pageerror", lambda e: errors.append("pageerror: %s" % e))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" and healthy[0] else None)
            asked = []  # every analysis request the page makes: (method, url, headers)
            page.on("request", lambda r: asked.append((r.method, r.url, r.headers)) if "/api/analysis" in r.url else None)
            asked_macro = []  # every macro request the page makes
            page.on("request", lambda r: asked_macro.append((r.method, r.url, r.headers)) if "/api/macro" in r.url else None)

            page.goto(BASE + "/")
            check("the backend serves the dashboard", page.title() == "Gold Terminal")
            links = page.get_by_role("navigation", name="Pages").get_by_role("link")
            check("fourteen pages in the navigation", links.count() == 14, links.count())

            check("top bar shows the broker connected", wait_for(lambda: page.get_by_text("Broker: connected").count() > 0, 20))
            check("top bar shows paper mode", page.get_by_text("Mode: paper").count() > 0)
            check("the activity stream goes live", wait_for(lambda: page.get_by_text("Activity stream: live").count() > 0, 15))

            def shown_bid():
                return float(page.locator("xpath=//div[text()='Bid']/following-sibling::div[1]").first.inner_text())

            check("the price tile is filled", wait_for(lambda: shown_bid() > 0, 15))
            api_bid = http("GET", "/api/market/tick")[1]["bid"]
            check("the bid on screen equals the bid from the API", abs(shown_bid() - api_bid) < 1e-6, (shown_bid(), api_bid))
            notes = page.get_by_role("note").filter(has_text="Not available")
            check("seven performance figures say Not available", notes.count() == 7, notes.count())
            check("no zero profit figures are invented", page.get_by_text(re.compile(r"[$]0[.]00|0 %|0[.]0%")).count() == 0)
            time.sleep(1.0)
            page.screenshot(path=str(shots / "overview.png"))

            go(page, "Live market")
            chart = page.get_by_test_id("price-chart")
            check("the chart draws candles", wait_for(lambda: "candles" in (chart.get_attribute("aria-label") or "")
                                                      and page.locator("[data-testid=price-chart] canvas").count() > 0, 15))
            # The backend keeps storing candles while this runs (its first backfill is followed by further syncs), so
            # compare the chart with what the API holds now, and give the chart one poll to catch up.
            def chart_count():
                m = re.search(r", (\d+) candles", chart.get_attribute("aria-label") or "")
                return int(m.group(1)) if m else None

            def stored_count():
                return http("GET", "/api/market/candles?timeframe=M1&limit=600")[1]["count"]

            agree = wait_for(lambda: chart_count() is not None and abs(chart_count() - stored_count()) <= 1, 20)
            check("the chart holds the stored candles", agree, (chart_count(), stored_count(), "first read was", api_candles))
            box = page.locator("[data-testid=price-chart] canvas").first.bounding_box()
            check("the chart canvas has a real size", box and box["width"] > 300 and box["height"] > 200, box)
            time.sleep(1.5)
            page.screenshot(path=str(shots / "market.png"))
            page.get_by_role("button", name="M5", exact=True).click()
            check("switching timeframe redraws the chart", wait_for(lambda: "M5 candlestick" in (chart.get_attribute("aria-label") or ""), 10))
            page.get_by_role("button", name="M1", exact=True).click()

            # ---- The analysis, drawn on the chart and listed on the Analysis page ------------------------------
            # It analyses the SYNTHETIC M15, H1, H4 and D1 candles seeded above (the test double's flat prices have
            # nothing to analyse). This checks that the chart really draws what the backend measured and that the
            # Analysis page shows what the backend replies. It says nothing about real prices.
            digits = http("GET", "/api/market/symbol")[1].get("digits")
            tolerance = 0.5 * 10 ** -digits + 1e-9 if isinstance(digits, int) else 1e-6

            def label():
                return chart.get_attribute("aria-label") or ""

            def pixels():
                return page.evaluate(PIXELS_JS, [EMA9, EMA20, SWEEP, DAYLINE, SWING, UP, DOWN, RANGELINE])

            def tick(name, on=True):
                box = page.get_by_role("checkbox", name=name)
                box.check() if on else box.uncheck()

            def legend():
                shown = {}
                for item in page.get_by_role("list", name="Moving averages").get_by_role("listitem").all():
                    m = re.match(r"EMA (\d+)\s+(.+)", item.inner_text().strip(), re.S)
                    if m:
                        shown[int(m.group(1))] = m.group(2).strip()
                return shown

            def last_averages(reply):
                return {int(p): v[-1] for p, v in reply["overlay"]["ema"].items()}

            def legend_is(reply):
                expected, shown = last_averages(reply), legend()
                if set(expected) != set(shown):
                    return False
                for period, last in expected.items():
                    text = shown[period]
                    if last is None:
                        if text != "needs more candles":
                            return False
                    elif not near(text, last, tolerance):
                        return False
                return True

            page.get_by_role("button", name="M15", exact=True).click()
            check("the chart holds the 150 synthetic M15 candles", wait_for(lambda: "M15 candlestick chart, 150 candles" in label(), 15), label())
            time.sleep(1.0)
            base = pixels()
            check("nothing is drawn, and nothing is asked of the backend, until something is chosen",
                  all(base[c] == 0 for c in (EMA9, EMA20, SWEEP, DAYLINE)) and not asked, (base, asked))
            m15 = http("GET", "/api/analysis/M15/overlay?limit=600")[1]
            o = m15["overlay"]
            check("the backend found swings, breaks, sweeps, a dealing range and levels in the synthetic candles",
                  bool(o["swings"] and o["breaks"] and o["sweeps"]) and o["dealing_range"] is not None and o["levels"] is not None,
                  {k: (len(v) if isinstance(v, list) else v is not None) for k, v in o.items() if k != "times"})

            def draws(kind, name, minimum, colours=None):
                """Ticks one kind and waits until the chart shows `minimum` more pixels of its colours than it did just
                before (or, with no colours given, `minimum` pixels that differ from just before)."""
                before = pixels()
                page.evaluate(SNAPSHOT_JS)
                tick(kind)

                def gained():
                    if colours:
                        return sum(pixels()[c] - before[c] for c in colours)
                    return page.evaluate(CHANGED_JS)

                ok = wait_for(lambda: gained() >= minimum, 15)
                check("%s (+%d pixels)" % (name, gained()), ok, (before, pixels()))

            draws(KINDS[0], "the moving averages are drawn", 200, [EMA9, EMA20])
            check("the legend gives the backend's latest value of every average", wait_for(lambda: legend_is(m15), 15), (legend(), last_averages(m15)))
            draws(KINDS[1], "swing highs and lows are drawn", 30, [SWING])
            draws(KINDS[2], "structure breaks are drawn", 100)
            draws(KINDS[3], "liquidity sweeps and equal levels are drawn", 30, [SWEEP])
            draws(KINDS[4], "the dealing range is drawn", 30, [RANGELINE])
            draws(KINDS[5], "the previous day and week levels are drawn", 30, [DAYLINE])
            time.sleep(1.0)
            page.screenshot(path=str(shots / "market-analysis.png"))

            page.get_by_role("button", name="H1", exact=True).click()
            check("switching the timeframe draws the analysis of the new timeframe",
                  wait_for(lambda: "H1 candlestick chart, 150 candles" in label() and pixels()[EMA9] >= 100, 20), (label(), pixels()[EMA9]))
            h1 = http("GET", "/api/analysis/H1/overlay?limit=600")[1]
            check("the legend now gives the backend's H1 averages", wait_for(lambda: legend_is(h1), 15), (legend(), last_averages(h1)))
            page.get_by_role("button", name="M15", exact=True).click()
            check("and back again", wait_for(lambda: "M15 candlestick chart" in label() and legend_is(m15), 20), label())
            for name in KINDS:
                tick(name, False)
            check("unticking everything removes every mark from the chart",
                  wait_for(lambda: all(pixels()[c] == 0 for c in (EMA9, EMA20, SWEEP, DAYLINE)), 10), pixels())
            check("with nothing chosen the page says so", page.get_by_text("Nothing is drawn until you choose it.").count() > 0)

            go(page, "Analysis")
            table = page.get_by_role("table", name="Bias of each timeframe")
            check("the Analysis page lists the five timeframes", wait_for(lambda: table.count() > 0 and table.get_by_role("row").count() == 6, 20),
                  text_of(table))
            mtf = http("GET", "/api/analysis/mtf?limit=600")[1]

            def rows_agree():
                rows = table.get_by_role("row").all()[1:]
                if len(rows) != len(mtf["timeframes"]):
                    return False
                for row, (name, t) in zip(rows, mtf["timeframes"].items()):
                    text = row.inner_text()
                    if not text.startswith(name):
                        return False
                    if t["status"] == "ok":
                        close = re.search(r"close ([0-9.]+)", text)
                        if t["bias"] not in text or not close or not near(close.group(1), t["close"], tolerance):
                            return False
                    elif "Not enough data" not in text or t["reason"] not in text:
                        return False
                return True

            check("each row of the table is the backend's reading of that timeframe", wait_for(rows_agree, 15), text_of(table))

            def value(row_label):
                return page.locator("xpath=//dt[normalize-space(text())='%s']/following-sibling::dd[1]" % row_label).first.inner_text().strip()

            def overall_agrees():
                overall = mtf["overall"]
                word = "not enough data" if overall["bias"] == "insufficient_data" else overall["bias"]
                score = value("Score")
                score_ok = score == "None" if overall["score"] is None else near(score, overall["score"], 0.005 + 1e-9)
                return word in value("Overall bias") and score_ok and value("Based on") == (", ".join(overall["timeframes_used"]) or "No timeframe")

            check("the overall bias, score and timeframes used are the backend's", wait_for(overall_agrees, 15), (mtf["overall"], value("Overall bias")))

            def indicators_agree(reply):
                ind, st = reply["analysis"]["indicators"], reply["analysis"]["structure"]
                pairs = [("EMA 9", ind["ema"]["9"], tolerance), ("EMA 20", ind["ema"]["20"], tolerance), ("EMA 50", ind["ema"]["50"], tolerance),
                         ("RSI", ind["rsi"], 0.05 + 1e-9), ("ADX", ind["adx"]["adx"], 0.05 + 1e-9), ("MACD histogram", ind["macd"]["histogram"], 0.005 + 1e-9)]
                if not all(near(value(name), expected, tol) for name, expected, tol in pairs):
                    return False
                equilibrium = (st["dealing_range"] or {}).get("equilibrium")
                return near(value("Equilibrium"), equilibrium, tolerance) and value("Volatility") == (reply["analysis"]["regime"]["volatility"] or "Not enough candles yet")

            m15a = http("GET", "/api/analysis/M15?limit=600")[1]
            check("the indicators of M15 are the backend's", wait_for(lambda: indicators_agree(m15a), 15), value("RSI"))
            page.get_by_role("button", name="H1", exact=True).click()
            h1a = http("GET", "/api/analysis/H1?limit=600")[1]
            check("choosing H1 shows the indicators of H1", wait_for(lambda: indicators_agree(h1a), 15), value("RSI"))
            page.get_by_role("button", name="H4", exact=True).click()
            check("VWAP is not reported on H4, as the backend says",
                  http("GET", "/api/analysis/H4?limit=600")[1]["analysis"]["indicators"]["vwap"]["applicable"] is False
                  and wait_for(lambda: value("VWAP") == "Not reported on this timeframe", 15), value("VWAP"))
            time.sleep(0.5)
            page.screenshot(path=str(shots / "analysis.png"), full_page=True)

            go(page, "System logs")
            check("the log shows the real startup event", wait_for(lambda: page.get_by_text("system.startup").count() > 0, 10))
            page.get_by_role("button", name="Engage kill switch").click()
            check("the kill switch engages from the header", wait_for(
                lambda: page.get_by_text("Kill switch engaged. Release in Settings").count() > 0, 10))
            check("the server agrees it is engaged", http("GET", "/api/safety")[1]["kill_switch"]["engaged"] is True)
            check("the engage event arrives over the WebSocket without a reload",
                  wait_for(lambda: page.get_by_text("safety.kill_switch.engaged").count() > 0, 10))
            page.screenshot(path=str(shots / "logs.png"))

            go(page, "Settings")
            check("live modes cannot be selected in the dashboard",
                  page.get_by_role("button", name="automated live").is_disabled()
                  and page.get_by_role("button", name="manual approval").is_disabled())
            check("releasing is impossible without the token",
                  page.get_by_role("button", name="Release kill switch").is_disabled())
            page.get_by_label("Token").fill(TOKEN)
            page.get_by_label("Reason for releasing").fill("smoke test released")
            page.get_by_role("button", name="Release kill switch").click()
            check("the kill switch is released with the token",
                  wait_for(lambda: http("GET", "/api/safety")[1]["kill_switch"]["engaged"] is False, 10))
            page.get_by_role("button", name="signal only").click()
            check("the mode changes to signal only", wait_for(lambda: http("GET", "/api/safety")[1]["mode"] == "signal_only", 10))
            page.get_by_role("button", name="paper", exact=True).click()
            check("the mode goes back to paper", wait_for(lambda: http("GET", "/api/safety")[1]["mode"] == "paper", 10))
            page.screenshot(path=str(shots / "settings.png"))

            go(page, "Overview")
            check("the account needs, and shows, real account data once the token is set",
                  wait_for(lambda: page.get_by_text("Free margin").count() > 0, 15))
            # the admin token is in the page's memory now: the analysis must still be asked for with a plain GET
            seen = len(asked)
            go(page, "Analysis")
            check("with the admin token set, the Analysis page still asks with GET and no token",
                  # (the table is looked up inside the wait because the browser's events are only delivered during a call into it)
                  wait_for(lambda: page.get_by_role("table", name="Bias of each timeframe").count() > 0 and len(asked) > seen + 1, 15)
                  and all(m == "GET" and "x-admin-token" not in h for m, _, h in asked[seen:]),
                  (seen, len(asked), [(m, u) for m, u, _ in asked[seen:seen + 3]]))
            # ---- The Macro page, from a SYNTHETIC calendar file and no data provider -------------------------------
            seen = len(asked_macro)
            go(page, "Macro")
            releases = page.get_by_role("table", name="Releases")
            check("the Macro page lists the four releases in the calendar file",
                  wait_for(lambda: releases.get_by_role("row").count() == 5, 15), releases.get_by_role("row").count())
            cal = http("GET", "/api/macro/calendar")[1]
            check("the calendar's state, source and file time come from the backend",
                  cal["calendar"]["state"] == "ok" and cal["calendar"]["source"] == "calendar file calendar.csv"
                  and cal["total_events"] == 4 and len(cal["events"]) == 4, cal["calendar"])
            cpi_row = releases.get_by_role("row").filter(has_text="CPI m/m (synthetic)")
            check("a released item shows the actual, the forecast and the previous figure from the file",
                  cpi_row.count() == 1 and all(t in cpi_row.inner_text() for t in ("0.4 % m/m", "0.3 % m/m", "0.2 % m/m", "above the forecast")),
                  cpi_row.inner_text() if cpi_row.count() else "no row")
            nfp_row = releases.get_by_role("row").filter(has_text="Nonfarm payrolls (synthetic)")
            check("a coming item says it has not been released and shows no invented actual",
                  nfp_row.count() == 1 and "not released" in nfp_row.inner_text() and "180 thousand" in nfp_row.inner_text())
            restriction = http("GET", "/api/macro/restriction")[1]
            check("the backend says trading is restricted, because a high-impact release is ten minutes away",
                  restriction["state"] == "restricted" and restriction["active"][0]["name"] == "SYNTHETIC release (smoke test)", restriction)
            check("the page shows the restriction and the release inside its window",
                  wait_for(lambda: page.get_by_text("SYNTHETIC release (smoke test) is inside its window.").count() > 0, 20))
            series_table = page.get_by_role("table", name="Series")
            check("with no data provider every series says unavailable and why, and none shows a number",
                  wait_for(lambda: series_table.get_by_role("row").count() == 13, 15)
                  and series_table.get_by_text("no macro data provider is configured (set GT_MACRO_PROVIDER)").count() == 12
                  and series_table.get_by_text("Unavailable", exact=True).count() >= 36)
            check("the bias says there is not enough data", page.get_by_text("not enough data").count() > 0
                  and http("GET", "/api/macro/bias")[1]["bias"] == "insufficient_data")
            check("no FRED notice is shown when FRED is not in use", page.get_by_text("uses the FRED").count() == 0)
            check("the Macro page asked with GET and no token, although the admin token is set",
                  len(asked_macro) > seen and all(m == "GET" and "x-admin-token" not in h for m, _, h in asked_macro[seen:]),
                  [(m, u) for m, u, _ in asked_macro[seen:seen + 3]])
            check("the health page entry for macro says not configured",
                  http("GET", "/api/health")[1]["macro"]["status"] == "not_configured")
            page.screenshot(path=str(shots / "macro.png"), full_page=True)

            go(page, "Overview")
            check("no browser errors while everything was healthy", not errors, errors[:3])

            healthy[0] = False
            stop(bridge)
            check("the page says the broker is gone when the bridge stops",
                  wait_for(lambda: page.get_by_text("Broker: connected").count() == 0, 30))
            check("the price is replaced by No live price, not an old number",
                  wait_for(lambda: page.get_by_text("No live price").count() > 0, 15))
            bridge = start_bridge(tmp, "bridge2.log")
            check("the page recovers when the bridge returns", wait_for(lambda: page.get_by_text("Broker: connected").count() > 0, 45))

            page.reload()
            go(page, "System logs")
            check("history survives a reload", wait_for(lambda: page.get_by_text("system.startup").count() > 0, 10))
            browser.close()
    finally:
        if backend:
            stop(backend)
        stop(bridge)
    print("\n%d/%d checks passed   (screenshots: %s)" % (sum(results), len(results), shots))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
