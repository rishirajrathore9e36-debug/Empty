"""End-to-end check against a REAL uvicorn process and a real websocket client.

Usage: python3 -m pip install websockets && python3 terminal/scripts/smoke_server.py
Starts the server twice on 127.0.0.1:8765 with a temporary database, so it also checks what survives
a real restart. Nothing here touches a broker: there is none yet.
"""
import asyncio
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import websockets

BACKEND = pathlib.Path(__file__).resolve().parents[1] / "backend"
PORT = 8765
BASE = "http://127.0.0.1:%d" % PORT
TOKEN = "smoke-admin-token-0123456789"
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("   [" + str(detail) + "]") if detail and not ok else ""))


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


def start(tmp, logname):
    env = dict(os.environ, PYTHONPATH=str(BACKEND), PYTHONDONTWRITEBYTECODE="1",
               GT_DATABASE_URL="sqlite:///%s/smoke.db" % tmp, GT_ADMIN_TOKEN=TOKEN, GT_ALLOW_LIVE="true",
               GT_WS_HEARTBEAT_SECONDS="1")
    log = open(os.path.join(tmp, logname), "w")
    proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "goldterm.app:create_app", "--factory",
                             "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
                            cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(100):
        try:
            if http("GET", "/api/health")[0] == 200:
                return proc, os.path.join(tmp, logname)
        except Exception:
            time.sleep(0.2)
    proc.kill()
    raise SystemExit("server did not start; log:\n" + open(os.path.join(tmp, logname)).read())


def stop(proc):
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()


async def websocket_checks():
    loop = asyncio.get_running_loop()
    async with websockets.connect("ws://127.0.0.1:%d/ws/activity?since=0" % PORT) as ws:
        hello = json.loads(await ws.recv())
        check("ws: hello arrives", hello["kind"] == "hello")
        seen = []
        while len(seen) < hello["last_seq"]:
            msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if msg["kind"] == "event":
                seen.append(msg["event"]["seq"])
        check("ws: replay is contiguous 1..last_seq", seen == list(range(1, hello["last_seq"] + 1)), seen)
        await loop.run_in_executor(None, lambda: http("POST", "/api/safety/kill-switch/engage", {"reason": "smoke"}))
        got = None
        for _ in range(10):
            msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if msg["kind"] == "event":
                got = msg["event"]
                break
        check("ws: a live event pushed after an HTTP action", got and got["type"] == "safety.kill_switch.engaged", got)
    async with websockets.connect("ws://127.0.0.1:%d/ws/activity" % PORT) as ws:
        await ws.recv()
        beat = json.loads(await asyncio.wait_for(ws.recv(), 5))
        check("ws: heartbeat when idle", beat["kind"] == "heartbeat", beat)
    try:
        async with websockets.connect("ws://127.0.0.1:%d/ws/activity" % PORT, origin="http://evil.example"):
            check("ws: foreign origin is refused", False, "connected")
    except websockets.exceptions.InvalidHandshake as exc:
        check("ws: foreign origin is refused", True)
    async with websockets.connect("ws://127.0.0.1:%d/ws/activity" % PORT, origin="http://localhost:5173") as ws:
        check("ws: dashboard origin is accepted", json.loads(await ws.recv())["kind"] == "hello")


def main():
    tmp = tempfile.mkdtemp()
    proc, log = start(tmp, "server1.log")
    try:
        st, h = http("GET", "/api/health")
        check("health: ok and not ready to trade", st == 200 and h["status"] == "ok" and h["trading_ready"]["ready"] is False)
        check("health: broker and market data reported as not connected",
              h["broker"]["status"] == "not_configured" and h["market_data"]["status"] == "not_configured")
        asyncio.run(websocket_checks())

        # live arming with the code read from the server's own log, as an operator would
        check("release needs the token", http("POST", "/api/safety/kill-switch/release", {"reason": "x"})[0] == 401)
        check("release with token", http("POST", "/api/safety/kill-switch/release", {"reason": "smoke over"}, TOKEN)[0] == 200)
        check("select live mode", http("POST", "/api/safety/mode", {"mode": "automated_live"}, TOKEN)[0] == 200)
        st, body = http("POST", "/api/safety/live/request-arm", None, TOKEN)
        check("request-arm response has no code", st == 200 and set(body) == {"challenge_expires_at"}, body)
        time.sleep(0.5)
        text = open(log).read()
        found = re.search(r"LIVE ARM CODE: ([0-9a-f]{8})", text)
        check("the arm code is visible in the server's own log output", bool(found), text[-300:])
        if found:
            code = found.group(1)
            st, body = http("POST", "/api/safety/live/arm", {"code": code}, TOKEN)
            check("arming with the logged code works", st == 200 and body["live"]["armed"] is True, body)
            check("code was not returned by any status/events call",
                  code not in json.dumps(http("GET", "/api/safety")[1]) and code not in json.dumps(http("GET", "/api/events?limit=1000")[1]))
        http("POST", "/api/safety/kill-switch/engage", {"reason": "engaged before restart"})
        check("kill switch engaged", http("GET", "/api/safety")[1]["kill_switch"]["engaged"] is True)
    finally:
        stop(proc)

    proc, log = start(tmp, "server2.log")
    try:
        st, safety = http("GET", "/api/safety")
        check("after a REAL restart: kill switch still engaged", safety["kill_switch"]["engaged"] is True, safety)
        check("after a REAL restart: mode reset to paper and live disarmed",
              safety["mode"] == "paper" and safety["live"]["armed"] is False, safety)
        types = [e["type"] for e in http("GET", "/api/events?limit=1000")[1]["events"]]
        check("shutdown and second startup were both recorded",
              "system.shutdown" in types and types.count("system.startup") == 2, types)
    finally:
        stop(proc)
    print("\n%d/%d checks passed" % (sum(results), len(results)))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
