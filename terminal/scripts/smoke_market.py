"""End to end check of the market data path across REAL processes and sockets.

Usage: python3 terminal/scripts/smoke_market.py      (needs the dev extras: pip install -e "terminal/backend[dev,ws]")

Starts the real backend (uvicorn) and the real gt_bridge.py, with the bridge talking to the MT5
TEST DOUBLE (scripts/fake_mt5_bridge.py) because this machine has no MetaTrader 5. So it proves the
wiring, signing, time correction, candle storage, disconnect detection and recovery across process
boundaries. It does NOT prove anything about a real terminal or a real broker.
"""
import json
import os
import pathlib
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = pathlib.Path(__file__).resolve().parent
BACKEND = HERE.parents[0] / "backend"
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
    results.append(ok)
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
    log = open(os.path.join(tmp, name), "w")
    return subprocess.Popen([sys.executable, "-B", str(HERE / "fake_mt5_bridge.py"), "--host", "127.0.0.1",
                             "--port", str(BRIDGE_PORT), "--symbols", "XAUUSD-VIP"], env=env, stdout=log,
                            stderr=subprocess.STDOUT)


def start_backend(tmp):
    env = dict(os.environ, PYTHONPATH=str(BACKEND), PYTHONDONTWRITEBYTECODE="1",
               GT_DATABASE_URL="sqlite:///%s/market-smoke.db" % tmp, GT_ADMIN_TOKEN=TOKEN,
               GT_BRIDGE_URL="http://127.0.0.1:%d" % BRIDGE_PORT, GT_BRIDGE_READ_KEY=KEY, GT_SYMBOL="XAUUSD-VIP",
               GT_MARKET_POLL_SECONDS="0.2", GT_CANDLE_SYNC_SECONDS="1", GT_CANDLE_TIMEFRAMES="M1,M5",
               GT_CANDLE_BACKFILL="60", GT_BRIDGE_TIMEOUT_SECONDS="2")
    log = open(os.path.join(tmp, "backend.log"), "w")
    return subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "goldterm.app:create_app", "--factory", "--host",
                             "127.0.0.1", "--port", str(API_PORT), "--log-level", "warning"], cwd=BACKEND, env=env,
                            stdout=log, stderr=subprocess.STDOUT)


def stop(proc):
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
    return proc.returncode


def health():
    return http("GET", "/api/health")[1]


def kinds():
    return [e["type"] for e in http("GET", "/api/events?type_prefix=marketdata.&limit=500")[1]["events"]]


def main():
    tmp = tempfile.mkdtemp()
    bridge = start_bridge(tmp, "bridge1.log")
    backend = start_backend(tmp)
    try:
        if bridge.poll() is not None:
            print("the bridge process exited early with code %s" % bridge.returncode)
        up = wait_for(lambda: health()["market_data"]["status"] == "ok", 30)
        check("backend and bridge came up and market data is ok", up, health() if up is False else "")
        h = health()
        check("broker is ok and the account is a demo account", h["broker"]["status"] == "ok" and h["broker"]["account_kind"] == "demo", h["broker"])
        check("still not trading-ready (execution is not built)", h["trading_ready"]["ready"] is False and
              h["trading_ready"]["blockers"] == ["execution: not built yet (Stage 10)"], h["trading_ready"])
        check("the offset gets measured from live ticks",
              wait_for(lambda: http("GET", "/api/market/tick")[1]["offset_source"] == "observed", 15))
        st, t = http("GET", "/api/market/tick")
        now = datetime.now(timezone.utc).timestamp()
        shown = datetime.fromisoformat(t["time_utc"].replace("Z", "+00:00")).timestamp()
        check("tick: real bid/ask from the bridge and fresh", st == 200 and (t["bid"], t["ask"]) == (3612.88, 3613.15) and t["freshness"] == "fresh", t)
        check("tick: UTC time is the real UTC time (the broker's +2 h is corrected)", abs(now - shown) < 5, (now, shown))
        check("tick: the raw broker time really was two hours ahead", abs((t["time_server"] - shown) - 7200) < 2, t)
        check("candles appear in the database on their own",
              wait_for(lambda: http("GET", "/api/market/candles?timeframe=M1&limit=500")[1]["count"] >= 30, 30))
        bars = http("GET", "/api/market/candles?timeframe=M1&limit=500")[1]["bars"]
        check("candle times are UTC: none from the future, the newest within 3 minutes",
              all(b["time"] <= time.time() for b in bars) and time.time() - bars[-1]["time"] < 180, bars[-1])
        check("M5 candles appear too", wait_for(lambda: http("GET", "/api/market/candles?timeframe=M5")[1]["count"] >= 10, 20))
        check("manual sync needs the token", http("POST", "/api/market/candles/sync", {"timeframe": "M1", "count": 10})[0] == 401)
        check("manual sync with the token works", http("POST", "/api/market/candles/sync", {"timeframe": "M1", "count": 10}, TOKEN)[0] == 200)
        check("account snapshot needs the token", http("GET", "/api/market/account")[0] == 401 and
              http("GET", "/api/market/account", None, TOKEN)[0] == 200)

        # unplug the bridge
        stop(bridge)
        check("losing the bridge flips the broker state within 15 s",
              wait_for(lambda: health()["broker"]["status"] == "disconnected", 15), health()["broker"])
        st, tick = http("GET", "/api/market/tick")
        check("no price is served while disconnected", st == 503 and "bid" not in tick and tick["state"] == "bridge_unreachable", tick)
        check("the disconnect was announced exactly once", kinds().count("marketdata.disconnected") == 1, kinds())
        status = http("GET", "/api/market/status")[1]
        check("status shows the last known tick flagged with its age", status["state"] == "disconnected" and
              status["last_known_tick"] is not None and status["last_known_tick"]["age_seconds"] is not None, status)

        # plug it back in
        bridge = start_bridge(tmp, "bridge2.log")
        check("the backend reconnects by itself", wait_for(lambda: health()["broker"]["status"] == "ok", 60), health()["broker"])
        check("fresh ticks again", wait_for(lambda: health()["market_data"]["status"] == "ok", 20), health()["market_data"])
        check("reconnect announced", kinds().count("marketdata.connected") == 2, kinds())
    finally:
        code = stop(backend)
        stop(bridge)
    import sqlite3  # the server is stopped: read its database directly
    con = sqlite3.connect(os.path.join(tmp, "market-smoke.db"))
    recorded = [row[0] for row in con.execute("select type from events order by id")]
    con.close()
    # newer uvicorn re-raises SIGTERM after a graceful stop, so the exit status is -15 and not 0
    check("the backend stopped gracefully with the poller running (own shutdown path ran)",
          code in (0, -signal.SIGTERM) and "system.shutdown" in recorded, (code, recorded[-3:]))
    print("\n%d/%d checks passed" % (sum(results), len(results)))
    if not all(results):
        for name in ("backend.log", "bridge1.log", "bridge2.log"):
            if os.path.exists(os.path.join(tmp, name)):
                print("--- %s\n%s" % (name, open(os.path.join(tmp, name)).read()[-1500:]))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
