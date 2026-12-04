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
               GT_SYMBOL="XAUUSD-VIP", GT_MARKET_POLL_SECONDS="1", GT_CANDLE_SYNC_SECONDS="2",
               GT_CANDLE_TIMEFRAMES="M1,M5", GT_CANDLE_BACKFILL="60", GT_BRIDGE_TIMEOUT_SECONDS="2")
    return subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "goldterm.app:create_app", "--factory", "--host", "127.0.0.1",
                             "--port", str(API_PORT), "--log-level", "warning"], cwd=BACKEND, env=env,
                            stdout=open(os.path.join(tmp, "backend.log"), "w"), stderr=subprocess.STDOUT)


def stop(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()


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

            page.goto(BASE + "/")
            check("the backend serves the dashboard", page.title() == "Gold Terminal")
            links = page.get_by_role("navigation", name="Pages").get_by_role("link")
            check("thirteen pages in the navigation", links.count() == 13, links.count())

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
