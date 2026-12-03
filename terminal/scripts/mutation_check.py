"""Break each safeguard in a scratch copy and check that the test suite notices.

Usage: python3 terminal/scripts/mutation_check.py [--dry] [NAME_SUBSTRING ...]
  --shard=I/N   run every Nth mutation starting at I (run shards side by side)
  --dry   only check that every mutation still matches the source exactly once
  names   run only the mutations whose name contains one of the given words
A mutation that no longer matches the source exactly once is reported as BAD MUTATION: the code
moved, so update the old/new strings below. A SURVIVED line means a safeguard has no test.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
SCR = pathlib.Path(tempfile.gettempdir()) / ("goldterm-mutation-check-%d" % os.getpid())
K = "goldterm/safety/kernel.py"
SVC = "goldterm/marketdata/service.py"
CLI = "goldterm/marketdata/client.py"
BR = "../mt5-bridge/gt_bridge.py"

MUTATIONS = [
    ("guard ignores the kill switch", K,
     'if kill["engaged"]:\n            reasons.append("the kill switch is engaged" + (":',
     'if False:\n            reasons.append("the kill switch is engaged" + (":'),
    ("corrupt kill-switch record fails OPEN", K,
     '"engaged": True, "reason": "kill-switch state is unreadable; failing closed"',
     '"engaged": False, "reason": "kill-switch state is unreadable; failing closed"'),
    ("unreadable DB reads as not engaged", K,
     'log.exception("cannot read the kill switch; failing closed")\n            return True',
     'log.exception("cannot read the kill switch; failing closed")\n            return False'),
    ("guard drops the server flag check", K,
     '            if not self._settings.allow_live:\n                reasons.append("live trading is disabled by server configuration (GT_ALLOW_LIVE is not true)")\n            if _armed_until(arm, now) is None:',
     '            if _armed_until(arm, now) is None:'),
    ("arming never expires", K,
     'return until if until > now else None', 'return until'),
    ("any arm code is accepted", K,
     'elif not hmac.compare_digest(', 'elif False and not hmac.compare_digest('),
    ("arm code leaks into the event log", K,
     '{"actor": actor, "challenge_expires_at": iso(expires)})',
     '{"actor": actor, "challenge_expires_at": iso(expires), "code": code})'),
    ("live mode selectable without the server flag", K,
     '                if not self._settings.allow_live:\n                    reasons.append("live-capable modes are disabled',
     '                if False:\n                    reasons.append("live-capable modes are disabled'),
    ("a mode change does not disarm", K,
     'if arm["armed_until"] or arm["challenge"]:  # any mode change disarms',
     'if False:  # any mode change disarms'),
    ("restart keeps a live mode", K,
     'elif before in LIVE_CAPABLE:', 'elif False:'),
    ("manual approval is not checked", K,
     'if info.needs_human_approval and not self._approved(approval_id):',
     'if False and not self._approved(approval_id):'),
    ("account kind is not checked", K,
     'if kind != "demo" and not self._settings.allow_real_account:',
     'if False:'),
    ("admin token is not compared", "goldterm/api/deps.py",
     'if not x_admin_token or not hmac.compare_digest(x_admin_token.encode("utf-8"), expected.encode("utf-8")):',
     'if False:'),
    ("no token configured opens the door", "goldterm/api/deps.py",
     'if not expected:', 'if False:'),
    ("websocket accepts any origin", "goldterm/api/ws.py",
     'if origin is not None and origin not in core.settings.allowed_origins:', 'if False:'),
    ("legacy pin is not enforced", "goldterm/legacy/loader.py",
     'if actual != pinned:', 'if False:'),
    ("events can be edited", "goldterm/db/models.py",
     'raise RuntimeError("events are append-only: updates are refused")', 'pass'),
    ("health claims the broker is fine when none is configured", SVC,
     'return ({"status": "not_configured",\n                     "detail": "No MT5 bridge is configured',
     'return ({"status": "ok",\n                     "detail": "No MT5 bridge is configured'),
    ("default mode is no longer paper", "goldterm/config.py",
     'default_mode: Mode = Mode.PAPER', 'default_mode: Mode = Mode.SIGNAL_ONLY'),
    # ---- Stage 3: time, data integrity and the bridge's own defences
    ("tick time is not corrected from broker time to UTC", SVC,
     'utc_epoch = tick["time_msc"] / 1000.0 - offset', 'utc_epoch = tick["time_msc"] / 1000.0'),
    ("candles are stored in broker time, not UTC", SVC,
     'open_time=_utc(t - offset)', 'open_time=_utc(t)'),
    ("a still-forming candle is stored", SVC, 'if t + step > latest:', 'if False:'),
    ("the offset is trusted after a single tick", "goldterm/marketdata/servertime.py",
     'if len(tail) < self._min_confirm or any(sample[0] != candidate for sample in tail):', 'if False:'),
    ("a repeated tick counts as new evidence", "goldterm/marketdata/servertime.py",
     'if tick_server_ms == self._last_key:', 'if False:'),
    ("stale ticks are never reported stale", "goldterm/marketdata/freshness.py",
     '    if age_seconds <= stale_limit:\n        return DELAYED\n    return STALE', '    return DELAYED'),
    ("a crossed market tick is accepted", SVC, 'if ask < bid:', 'if False:'),
    ("health says market data is ok whatever the freshness", SVC,
     'status = {FRESH: "ok", DELAYED: "delayed", STALE: "stale", CLOCK_ERROR: "clock_error"}.get(freshness, "unavailable")',
     'status = "ok"'),
    ("candles are stored with an old measurement of the offset", SVC,
     'if age is None or age > OFFSET_RECENT_SECONDS or offset is None:', 'if age is None or offset is None:'),
    ("a clock change under way is not noticed when storing candles", SVC,
     'if fresh_reading is not None and fresh_reading != offset:', 'if False:'),
    ("guessed-offset candles are labelled observed", SVC,
     'basis = "observed" if valid_from is not None and t >= valid_from else "assumed"', 'basis = "observed"'),
    ("a lost connection is announced as connected", SVC, 'if state == "connected":', 'if True:'),
    ("an unsigned bridge reply is accepted", CLI,
     'raise BridgeBadResponse("unsigned reply with HTTP status %d: not trusted" % status)',
     'return _json_object(raw, strict=False)'),
    ("the bridge reply signature is not checked", CLI,
     'if not signature_ok(self._key, response_message(nonce, ts, status, raw), signature):', 'if False:'),
    ("a reply for another request is accepted", CLI, 'if reply_nonce != nonce:', 'if False:'),
    ("environment proxies are used for the bridge", CLI,
     'urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())',
     'urllib.request.build_opener(_NoRedirect())'),
    ("a short bridge key is accepted in the settings", "goldterm/config.py",
     'if len(self.bridge_key or "") < MIN_BRIDGE_KEY_LENGTH:', 'if False:'),
    ("the account snapshot needs no token", "goldterm/api/market.py",
     '@router.get("/account", dependencies=[Depends(require_admin)])', '@router.get("/account")'),
    ("candle syncing needs no token", "goldterm/api/market.py",
     '@router.post("/candles/sync", dependencies=[Depends(require_admin)])', '@router.post("/candles/sync")'),
    ("health no longer lists execution as missing", "goldterm/api/health.py",
     'blockers = ["execution: not built yet (Stage 10)"]', 'blockers = []'),
    ("the bridge answers POST", BR, 'if method != "GET":', 'if False:'),
    ("the bridge does not check signatures", BR,
     'if not signature_ok(self.key, request_message(method, target, ts, nonce), signature):', 'if False:'),
    ("the bridge allows replayed requests", BR, 'if self.nonces.seen_or_add(nonce):', 'if False:'),
    ("the bridge ignores clock skew", BR, 'if skew > MAX_SKEW_SECONDS:', 'if False:'),
    ("the bridge ignores its address allow-list", BR, 'if not self._ip_allowed(peer_ip):', 'if False:'),
    ("the bridge serves symbols outside its allow-list", BR, 'if name not in self.symbols:', 'if False:'),
    ("the bridge exposes the whole account login", BR,
     '"login_masked": _mask_login(getattr(info, "login", None))',
     '"login_masked": str(getattr(info, "login", None))'),
    ("the bridge lets NaN through", BR, 'return x if math.isfinite(x) else None', 'return x'),
    ("the bridge accepts a short key", BR, 'if len(key) < MIN_KEY_LENGTH:\n            raise ValueError', 'if False:\n            raise ValueError'),
    ("the bridge listens on the network without an allow-list", BR,
     'if not allow_ips:\n            return _fail("refusing to listen', 'if False:\n            return _fail("refusing to listen'),
    ("the bridge hammers MT5 with initialize()", BR,
     'if self._last_attempt is not None and now - self._last_attempt < self.RETRY_SECONDS:', 'if False:'),
    ("the bridge serves data while MT5 is cut off from the broker", BR,
     'if not getattr(info, "connected", False):', 'if False:'),
]


def fresh():
    if SCR.exists():
        shutil.rmtree(SCR)
    (SCR / "terminal").mkdir(parents=True)
    shutil.copytree(REPO / "terminal" / "backend", SCR / "terminal" / "backend",
                    ignore=shutil.ignore_patterns("__pycache__", "*.db*"))
    shutil.copytree(REPO / "terminal" / "mt5-bridge", SCR / "terminal" / "mt5-bridge",
                    ignore=shutil.ignore_patterns("__pycache__"))
    for d in REPO.glob("trader-*"):
        (SCR / d.name).mkdir()
        for f in d.glob("*.py"):
            shutil.copy(f, SCR / d.name / f.name)


def run_suite():
    try:
        p = subprocess.run([sys.executable, "-B", "-m", "pytest", "-x", "-q", "--tb=no"],
                           cwd=SCR / "terminal" / "backend", capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:  # a hang is a failure too, but it means a test should fail fast instead
        return 1, "TIMED OUT: a test hung with this breakage; make it fail fast"
    return p.returncode, (p.stdout.strip().splitlines() or [""])[-1]


def main(argv):
    dry = "--dry" in argv
    words = [a for a in argv if not a.startswith("--")]  # keywords, not flags
    chosen = [m for m in MUTATIONS if not words or any(w in m[0] for w in words)]
    shard = next((a for a in argv if a.startswith("--shard=")), None)
    if shard:  # --shard=I/N runs every Nth mutation, so several shards can run side by side
        index, count = (int(part) for part in shard.split("=", 1)[1].split("/"))
        chosen = chosen[index::count]
    survivors, total = [], len(chosen)
    for name, rel, old, new in chosen:
        fresh()
        path = SCR / "terminal" / "backend" / rel
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            print("BAD MUTATION (matches %d times): %s" % (text.count(old), name))
            survivors.append(name + " [bad mutation]")
            continue
        if dry:
            print("matches   %s" % name)
            continue
        path.write_text(text.replace(old, new), encoding="utf-8")
        code, tail = run_suite()
        caught = code != 0
        print("%-9s %s   (%s)" % ("caught" if caught else "SURVIVED", name, tail), flush=True)
        if not caught:
            survivors.append(name)
    if not dry and (not words or any(w in "agent imports the safety kernel" for w in words)) \
            and (not shard or shard.startswith("--shard=0/")):
        # a forbidden import added to the agent package must break the layering test
        total += 1
        fresh()
        agent = SCR / "terminal" / "backend" / "goldterm" / "agent"
        agent.mkdir()
        (agent / "__init__.py").write_text("")
        (agent / "sneaky.py").write_text("from ..safety import kernel\n")
        code, tail = run_suite()
        print("%-9s %s   (%s)" % ("caught" if code != 0 else "SURVIVED", "agent imports the safety kernel", tail))
        if code == 0:
            survivors.append("agent imports the safety kernel")
    if SCR.exists():
        shutil.rmtree(SCR)
    print("\n%d mutations, %d survived: %s" % (total, len(survivors), survivors or "none"))
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
