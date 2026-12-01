"""Break each safeguard in a scratch copy and check that the test suite notices.

Usage: python3 terminal/scripts/mutation_check.py
A mutation that no longer matches the source exactly once is reported as BAD MUTATION: the code
moved, so update the old/new strings below. A SURVIVED line means a safeguard has no test.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
SCR = pathlib.Path(tempfile.gettempdir()) / "goldterm-mutation-check"
K = "goldterm/safety/kernel.py"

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
    ("health claims the broker is fine", "goldterm/api/health.py",
     '_BROKER = {"status": "not_configured"', '_BROKER = {"status": "ok"'),
    ("default mode is no longer paper", "goldterm/config.py",
     'default_mode: Mode = Mode.PAPER', 'default_mode: Mode = Mode.SIGNAL_ONLY'),
]


def fresh():
    if SCR.exists():
        shutil.rmtree(SCR)
    (SCR / "terminal").mkdir(parents=True)
    shutil.copytree(REPO / "terminal" / "backend", SCR / "terminal" / "backend",
                    ignore=shutil.ignore_patterns("__pycache__", "*.db*"))
    for d in REPO.glob("trader-*"):
        (SCR / d.name).mkdir()
        for f in d.glob("*.py"):
            shutil.copy(f, SCR / d.name / f.name)


def run_suite():
    p = subprocess.run([sys.executable, "-B", "-m", "pytest", "-x", "-q", "--tb=no"],
                       cwd=SCR / "terminal" / "backend", capture_output=True, text=True, timeout=300)
    return p.returncode, (p.stdout.strip().splitlines() or [""])[-1]


def main():
    survivors = []
    for name, rel, old, new in MUTATIONS:
        fresh()
        path = SCR / "terminal" / "backend" / rel
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            print("BAD MUTATION (matches %d times): %s" % (text.count(old), name))
            survivors.append(name + " [bad mutation]")
            continue
        path.write_text(text.replace(old, new), encoding="utf-8")
        code, tail = run_suite()
        caught = code != 0
        print("%-9s %s   (%s)" % ("caught" if caught else "SURVIVED", name, tail))
        if not caught:
            survivors.append(name)
    # a forbidden import added to the agent package must break the layering test
    fresh()
    agent = SCR / "terminal" / "backend" / "goldterm" / "agent"
    agent.mkdir()
    (agent / "__init__.py").write_text("")
    (agent / "sneaky.py").write_text("from ..safety import kernel\n")
    code, tail = run_suite()
    print("%-9s %s   (%s)" % ("caught" if code != 0 else "SURVIVED", "agent imports the safety kernel", tail))
    if code == 0:
        survivors.append("agent imports the safety kernel")
    shutil.rmtree(SCR)
    print("\n%d mutations, %d survived: %s" % (len(MUTATIONS) + 1, len(survivors), survivors or "none"))
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())
