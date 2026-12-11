"""End to end check of the setup launcher (terminal/gold.py) with REAL processes.

Usage: python3 terminal/scripts/smoke_launcher.py [--quick]

What it does, in a throw-away folder (GOLD_HOME) and on free ports:
  1. `gold.py bridge` is run the way the Windows laptop runs it, except that the MT5 TEST DOUBLE
     (scripts/fake_mt5_bridge.py) stands in for gt_bridge.py + MetaTrader 5. The launcher makes a key,
     runs the read-only check, requires a demo account and starts the bridge.
  2. `gold.py terminal` is run the way the Mac runs it: it makes a private Python environment,
     installs the backend, saves its settings, starts the backend and serves the dashboard.
     (--quick reuses this Python instead of making the environment, to skip the install.)
  3. It checks that market data really flows from the bridge to the backend, that the dashboard is
     served, that the files are private, that no secret appears in any command line or output, and
     that a second run reuses the saved settings without asking anything.

NOT covered, because this machine is not the Windows laptop: the Windows firewall command (netsh), the
MetaTrader5 package, and a real broker. The bridge here serves FAKE data.
"""
import json
import os
import pathlib
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
TERMINAL = HERE.parent
GOLD = TERMINAL / "gold.py"
FAKE_BRIDGE = HERE / "fake_mt5_bridge.py"
QUICK = "--quick" in sys.argv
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
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("   [" + str(detail)[:400] + "]") if detail and not ok else ""), flush=True)


def get(path, timeout=5):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as reply:
        return reply.status, reply.read()


def get_json(path):
    status, body = get(path)
    return json.loads(body)


def wait_for(predicate, timeout, step=0.5):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


def port_open(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def launch(args, home, log_path):
    env = dict(os.environ, GOLD_HOME=str(home), PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
    env.pop("GT_BRIDGE_READ_KEY", None)
    log = open(log_path, "w")
    return subprocess.Popen([sys.executable, "-B", str(GOLD)] + args, env=env, stdin=subprocess.DEVNULL, stdout=log,
                            stderr=subprocess.STDOUT)


def stop(proc, name):
    """Ctrl+C, the way the person stops it. Only processes started here."""
    if proc.poll() is None:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            check(name + " stopped on Ctrl+C", False, "had to be killed")
            return
    check(name + " stopped on Ctrl+C", proc.returncode == 0, proc.returncode)


def all_command_lines():
    return subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="gold-launcher-smoke-"))
    home = tmp / "home"
    bridge = terminal = None
    try:
        # 1. the Windows laptop's command
        bridge = launch(["bridge", "--allow-ip", "127.0.0.1", "--port", str(BRIDGE_PORT), "--test-double", str(FAKE_BRIDGE)],
                        home, tmp / "bridge.log")
        up = wait_for(lambda: port_open(BRIDGE_PORT), 30)
        said = (tmp / "bridge.log").read_text()
        check("bridge: it ran the check, saw a demo account and started listening", up and "MT5 reports a demo account" in said, said[-600:])
        key_file = home / "bridge.key"
        key = key_file.read_text().strip() if key_file.exists() else ""
        check("bridge: a 64 character random key was made", bool(re.fullmatch(r"[0-9a-f]{64}", key)))
        check("bridge: the key file is readable only by you", key_file.exists() and mode(key_file) == 0o600, oct(mode(key_file)) if key_file.exists() else "")
        check("bridge: the key was never printed", key and key not in said)
        check("bridge: the key is in no process command line", key and key not in all_command_lines())
        check("bridge: it remembers the allowed computer and symbol",
              (home / "bridge.settings").read_text().split() == ["allow_ip=127.0.0.1", "symbol=XAUUSD-VIP"])
        check("bridge: it says what address to give the Mac", "On the Mac, the bridge address is:  http://" in said and str(BRIDGE_PORT) in said)

        # a bad Mac address stops it before anything starts
        bad = launch(["bridge", "--allow-ip", "8.8.8.8", "--port", str(free_port()), "--test-double", str(FAKE_BRIDGE)],
                     tmp / "home-bad", tmp / "bad.log")
        bad.wait(timeout=30)
        check("bridge: a public address is refused as the allowed computer",
              bad.returncode != 0 and "not an address on your own network" in (tmp / "bad.log").read_text())

        # 2. the Mac's command (first run)
        args = ["terminal", "--bridge-url", "http://127.0.0.1:%d" % BRIDGE_PORT, "--key-file", str(key_file), "--port", str(API_PORT),
                "--no-browser", "--no-build"] + (["--no-venv"] if QUICK else [])
        started = time.time()
        terminal = launch(args, home, tmp / "terminal1.log")
        up = wait_for(lambda: get_json("/api/health")["status"] == "ok", 600 if not QUICK else 90, 1.0)
        said1 = (tmp / "terminal1.log").read_text()
        check("terminal: the backend came up (%.0f s, includes the first-time install)" % (time.time() - started), up, said1[-800:])
        token_file = home / "terminal.settings"
        settings = {}
        for line in token_file.read_text().splitlines() if token_file.exists() else []:
            name, _, value = line.partition("=")
            settings[name] = value
        check("terminal: settings saved with the bridge address, the key and a long admin token",
              settings.get("GT_BRIDGE_URL") == "http://127.0.0.1:%d" % BRIDGE_PORT and settings.get("GT_BRIDGE_READ_KEY") == key
              and len(settings.get("GT_ADMIN_TOKEN", "")) >= 16 and settings.get("GT_SYMBOL") == "XAUUSD-VIP", sorted(settings))
        check("terminal: the settings file is readable only by you", token_file.exists() and mode(token_file) == 0o600)
        token = settings.get("GT_ADMIN_TOKEN", "")
        check("terminal: neither the key nor the admin token was printed", key not in said1 and token and token not in said1)
        lines = all_command_lines()
        check("terminal: neither secret is in any process command line", key not in lines and token and token not in lines)
        check("terminal: market data flows from the bridge to the backend",
              wait_for(lambda: get_json("/api/health")["market_data"]["status"] == "ok", 90), get_json("/api/health")["market_data"])
        health = get_json("/api/health")
        check("terminal: the broker is a demo account and it is still not trading-ready",
              health["broker"].get("account_kind") == "demo" and health["trading_ready"]["ready"] is False, health["broker"])
        status, page = get("/")
        check("terminal: the dashboard is served from the same address", status == 200 and b"<div id=\"root\">" in page)
        tick = get_json("/api/market/tick")
        check("terminal: a live tick arrives (the test double's constant prices)", (tick["bid"], tick["ask"]) == (3612.88, 3613.15), tick)
        check("terminal: its database is in the local folder", (home / "goldterm.db").exists())
        check("terminal: it listens only on this computer",
              "--host 127.0.0.1" in lines and "0.0.0.0" not in " ".join(l for l in lines.splitlines() if "uvicorn" in l))
        status_out = subprocess.run([sys.executable, "-B", str(GOLD), "status"], env=dict(os.environ, GOLD_HOME=str(home)),
                                    capture_output=True, text=True).stdout
        check("status: shows what is set up and no secret",
              "Admin token made:       yes" in status_out and key not in status_out and token not in status_out, status_out)
        stop(terminal, "terminal")
        check("terminal: the backend process is gone after Ctrl+C", wait_for(lambda: not port_open(API_PORT), 15))

        # 3. second run: nothing is asked, nothing is installed again
        terminal = launch(["terminal", "--port", str(API_PORT), "--no-browser", "--no-build"] + (["--no-venv"] if QUICK else []),
                          home, tmp / "terminal2.log")
        again = wait_for(lambda: get_json("/api/health")["market_data"]["status"] == "ok", 60, 1.0)
        said2 = (tmp / "terminal2.log").read_text()
        check("terminal: a second run reuses the saved settings and comes up with market data", again, said2[-600:])
        check("terminal: the second run did not install or ask again", "Installing" not in said2 and "Made an admin token" not in said2)
        check("terminal: the admin token is unchanged", token and token in token_file.read_text())
        stop(terminal, "terminal (second run)")
        terminal = None

        # a bad bridge address stops the Mac's command before it starts anything
        refused = launch(["terminal", "--bridge-url", "http://8.8.8.8:8765", "--key-file", str(key_file), "--port", str(free_port()),
                          "--no-browser", "--no-build", "--no-venv"], tmp / "home-bad2", tmp / "refused.log")
        refused.wait(timeout=60)
        check("terminal: a public bridge address is refused", refused.returncode != 0 and
              "not an address on your own network" in (tmp / "refused.log").read_text())

        stop(bridge, "bridge")
        check("bridge: the bridge process is gone after Ctrl+C", wait_for(lambda: not port_open(BRIDGE_PORT), 15))
        bridge = None
    finally:
        for proc in (terminal, bridge):
            if proc is not None and proc.poll() is None:
                proc.kill()
        print("\nLogs and the throw-away settings folder: %s" % tmp)
    passed = sum(results)
    print("\n%d of %d checks passed" % (passed, len(results)))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
