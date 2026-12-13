#!/usr/bin/env python3
"""Gold Terminal launcher: one command for each laptop. Standard library only, Python 3.8 or newer.

    python gold.py bridge      on the Windows laptop that has MetaTrader 5: starts the read-only bridge
    python3 gold.py terminal   on the Mac (or any computer): starts the backend and the dashboard
    python3 gold.py address    shows this computer's address on your Wi-Fi
    python3 gold.py status     shows what is set up (never a secret)
    python3 gold.py macro      Mac: choose the macro data (a FRED key typed hidden, an economic calendar file)
    python gold.py key         on the Windows laptop: shows the bridge key, only when you ask
    python3 gold.py token      shows the admin token, only when you ask

Everything it remembers lives in the folder `.gold` next to this file (git-ignored, and the files are
readable only by you where the system allows it). It never asks for, or stores, a broker login or an
MT5 password, and it never prints the bridge key or the admin token unless you run `token`.
It cannot trade: the bridge it starts is read-only and nothing here places an order.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import ipaddress
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Dict, List, NoReturn, Optional, Sequence, Tuple
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("GOLD_HOME") or (HERE / ".gold")).expanduser()

DEFAULT_SYMBOL = "XAUUSD-VIP"
BRIDGE_PORT = 8765
BACKEND_PORT = 8000
FIREWALL_RULE = "GoldTerminalBridge"
MIN_KEY_LENGTH = 32
MIN_TOKEN_LENGTH = 16
MIN_PYTHON = (3, 11)  # the backend needs it; the bridge and this launcher run on older ones


# ---- small helpers -----------------------------------------------------------------------------------

def say(text: str = "") -> None:
    print(text, flush=True)


def die(text: str) -> NoReturn:
    print("\nStopped: " + text, file=sys.stderr, flush=True)
    sys.exit(1)


def write_private(path: Path, text: str) -> None:
    """Writes a file only its owner can read, where the system supports that."""
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(str(path), flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    try:
        os.chmod(str(path), 0o600)
    except OSError:
        pass  # Windows ignores it


def read_settings(path: Path) -> Dict[str, str]:
    """KEY=VALUE lines. Blank lines and lines starting with # are skipped."""
    values: Dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                name, value = line.split("=", 1)
                values[name.strip()] = value.strip()
    return values


def write_settings(path: Path, values: Dict[str, str]) -> None:
    for name, value in values.items():
        if "\n" in value or "\r" in value:
            raise ValueError("%s must be a single line" % name)
    write_private(path, "".join("%s=%s\n" % (name, value) for name, value in values.items()))


FRED_KEY = re.compile(r"[a-z0-9]{32}")


def valid_fred_key(text: str) -> str:
    """A FRED key is 32 lowercase letters and digits. The text of a wrong one is never repeated back."""
    key = (text or "").strip()
    if not FRED_KEY.fullmatch(key):
        raise ValueError("that is not a FRED key: it is 32 lowercase letters and digits (make one for free on the FRED website)")
    return key


def ask(prompt: str, default: Optional[str] = None, secret: bool = False) -> str:
    if not sys.stdin.isatty():
        if default is not None:
            return default
        die("this needs an answer to '%s' and there is no keyboard attached. Give it as an option (see --help)." % prompt)
    shown = "%s%s: " % (prompt, " [%s]" % default if default else "")
    answer = (getpass.getpass(shown) if secret else input(shown)).strip()
    return answer or (default or "")


def new_secret(nbytes: int = 32) -> str:
    return secrets.token_hex(nbytes)


def lan_address() -> Optional[str]:
    """This computer's address on the local network. Nothing is sent: a UDP socket is only pointed somewhere."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        address = probe.getsockname()[0]
    except OSError:
        return None
    finally:
        probe.close()
    return None if address.startswith("127.") else address


def valid_private_ip(text: str) -> str:
    """The address of a computer on your own network (or this one). Returns it, or raises ValueError."""
    try:
        ip = ipaddress.IPv4Address(text.strip())
    except ValueError:
        raise ValueError("%r is not an address like 192.168.1.20" % text)
    if ip.is_unspecified or ip.is_multicast or not (ip.is_private or ip.is_loopback):
        raise ValueError("%s is not an address on your own network (it should look like 192.168.x.x or 10.x.x.x)" % ip)
    return str(ip)


def valid_bridge_url(text: str) -> str:
    """http://address:port of the bridge. The bridge speaks plain HTTP, so only addresses on your own network."""
    parts = urlsplit(text.strip())
    if parts.scheme != "http" or not parts.hostname:
        raise ValueError("the bridge address must look like http://192.168.1.20:%d" % BRIDGE_PORT)
    try:
        port = parts.port
    except ValueError:
        raise ValueError("the port in the bridge address is not a number")
    if port is None:
        raise ValueError("the bridge address needs a port, for example http://192.168.1.20:%d" % BRIDGE_PORT)
    if re.fullmatch(r"[0-9.]+", parts.hostname):
        valid_private_ip(parts.hostname)
    elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", parts.hostname):
        raise ValueError("the bridge address has an odd host name")
    return "http://%s:%d" % (parts.hostname, port)


def valid_key(text: str) -> str:
    key = text.strip()
    if len(key) < MIN_KEY_LENGTH or re.search(r"\s", key):
        raise ValueError("the key must be at least %d characters with no spaces" % MIN_KEY_LENGTH)
    return key


def sqlite_url(path: Path) -> str:
    return "sqlite:///" + path.resolve().as_posix()


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def python_version(exe: str) -> Optional[Tuple[int, int]]:
    try:
        out = subprocess.run([exe, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], capture_output=True,
                             text=True, timeout=20).stdout.strip()
        major, minor = out.split(".")
        return int(major), int(minor)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def find_python(minimum: Tuple[int, int] = MIN_PYTHON) -> Optional[str]:
    """A Python of at least `minimum`: the one running this, or a newer one found on the PATH."""
    names = [sys.executable] + ["python%s" % v for v in ("3.14", "3.13", "3.12", "3.11")] + ["python3", "python"]
    names += ["/opt/homebrew/bin/python3", "/usr/local/bin/python3"]  # Homebrew on Apple silicon and on Intel
    names += ["/Library/Frameworks/Python.framework/Versions/3.%d/bin/python3" % v for v in (14, 13, 12, 11)]  # python.org
    seen = set()
    for name in names:
        exe = name if os.path.isabs(name) else shutil.which(name)
        if not exe or exe in seen:
            continue
        seen.add(exe)
        version = python_version(exe)
        if version and version >= minimum:
            return exe
    return None


def keep_awake(child_pid: int) -> Optional[subprocess.Popen]:
    """Asks the computer not to sleep while the child runs. Best effort: says so when it cannot."""
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        return subprocess.Popen(["caffeinate", "-i", "-w", str(child_pid)])
    if os.name == "nt":
        try:
            import ctypes
            # ES_CONTINUOUS | ES_SYSTEM_REQUIRED: stay awake for as long as this window is open
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # type: ignore[attr-defined]
        except Exception:
            say("Could not ask Windows to stay awake. Set Settings, System, Power, Screen and sleep, to Never while plugged in.")
    return None


def stop_child(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def run_until_stopped(cmd: Sequence[str], env: Dict[str, str], cwd: Optional[Path] = None) -> int:
    """Runs a long process in the foreground. Ctrl+C stops it cleanly."""
    proc = subprocess.Popen(list(cmd), env=env, cwd=str(cwd) if cwd else None)
    awake = keep_awake(proc.pid)
    try:
        return proc.wait()
    except KeyboardInterrupt:
        say("\nStopping.")
        stop_child(proc)
        return 0  # stopping it with Ctrl+C is the normal way to end it
    finally:
        if awake:
            awake.terminate()


# ---- the Windows laptop: the bridge --------------------------------------------------------------------

def bridge_script(override: Optional[str] = None) -> Optional[Path]:
    if override:
        return Path(override).expanduser() if Path(override).expanduser().is_file() else None
    for candidate in (HERE / "gt_bridge.py", HERE / "mt5-bridge" / "gt_bridge.py", Path.cwd() / "gt_bridge.py"):
        if candidate.is_file():
            return candidate
    return None


def bridge_command(script: Path, symbol: str, allow_ip: str, port: int = BRIDGE_PORT, check: bool = False) -> List[str]:
    """The bridge's command line. The key is never in it: it travels in the environment."""
    cmd = [sys.executable, str(script), "--symbols", symbol]
    if check:
        return cmd + ["--check"]
    return cmd + ["--host", "0.0.0.0", "--port", str(port), "--allow-ip", allow_ip]


def firewall_commands(allow_ip: str, port: int = BRIDGE_PORT) -> Tuple[List[str], List[str]]:
    """(remove the old rule, add the new one): only the Mac may reach the bridge's port."""
    base = ["netsh", "advfirewall", "firewall"]
    return (base + ["delete", "rule", "name=" + FIREWALL_RULE],
            base + ["add", "rule", "name=" + FIREWALL_RULE, "dir=in", "action=allow", "protocol=TCP",
                    "localport=%d" % port, "remoteip=" + allow_ip])


def is_windows_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return False


def set_firewall(allow_ip: str, port: int) -> None:
    remove, add = firewall_commands(allow_ip, port)
    if is_windows_admin():
        subprocess.run(remove, capture_output=True)
        done = subprocess.run(add, capture_output=True, text=True)
        if done.returncode == 0:
            say("Windows firewall: only %s may reach port %d." % (allow_ip, port))
            return
        say("The firewall rule could not be set (%s)." % (done.stdout or done.stderr).strip())
    say("The firewall rule needs an Administrator Command Prompt. Open one (Start, type cmd, right click, Run as administrator) and run:")
    say("   " + " ".join(add))
    say("You only need to do this once, or again if the Mac's address changes. The bridge keeps running meanwhile.")


ACCOUNT_KIND = re.compile(r"'kind': '([a-z]+)'")


def account_kind(check_output: str) -> Optional[str]:
    """demo / real / unknown, as the bridge's own check printed it. None if it printed no account line."""
    found = ACCOUNT_KIND.search(check_output)
    return found.group(1) if found else None


def run_check(cmd: List[str], env: Dict[str, str]) -> Tuple[int, str]:
    """Runs the bridge's read-only check, showing its output as it goes."""
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    lines: List[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        lines.append(line)
        sys.stdout.write(line)
        sys.stdout.flush()
    return proc.wait(), "".join(lines)


def cmd_bridge(args: argparse.Namespace) -> int:
    test_double = getattr(args, "test_double", None)
    if os.name != "nt" and not args.dry_run and not test_double:
        die("the MT5 bridge runs on the Windows laptop (the MetaTrader5 package exists only for Windows). "
            "Run this there. To see what it would do here, add --dry-run.")
    script = bridge_script(test_double)
    if script is None:
        die("gt_bridge.py was not found. Put it in the same folder as gold.py (it is in the mt5-bridge folder of the project).")
    settings_file = HOME / "bridge.settings"
    saved = read_settings(settings_file)

    allow = args.allow_ip or saved.get("allow_ip")
    if not allow:
        say("The bridge answers only one computer: your Mac. On the Mac run `python3 gold.py address` to see its address.")
        allow = ask("Mac address", None)
    try:
        allow = valid_private_ip(allow)
    except ValueError as problem:
        die(str(problem))
    symbol = (args.symbol or saved.get("symbol") or DEFAULT_SYMBOL).strip()
    if not re.fullmatch(r"[A-Za-z0-9._#-]{1,24}", symbol):
        die("%r does not look like a symbol name" % symbol)
    port = args.port

    key_file = HOME / "bridge.key"
    if key_file.is_file():
        try:
            key = valid_key(key_file.read_text(encoding="utf-8"))
        except ValueError as problem:
            die("%s: %s. Delete the file to make a new one." % (key_file, problem))
        say("Using the key in %s" % key_file)
    elif args.dry_run:
        key = "(a new key would be made)" + "x" * MIN_KEY_LENGTH
        say("Would make a new key in %s" % key_file)
    else:
        key = new_secret()
        write_private(key_file, key + "\n")
        say("Made a new key (kept in %s). The Mac will ask for it: `python gold.py key` shows it here when you need it." % key_file)
        say("Type or copy it only between your own two computers; never into a chat or message.")

    if not args.dry_run:
        write_settings(settings_file, {"allow_ip": allow, "symbol": symbol})
        if not test_double:
            try:
                import MetaTrader5  # noqa: F401
            except ImportError:
                say("Installing the MetaTrader5 package (once).")
                if subprocess.run([sys.executable, "-m", "pip", "install", "MetaTrader5"]).returncode != 0:
                    die("pip could not install MetaTrader5. Python 3.12, 3.13 or 3.14 for Windows (64 bit) is needed.")

    env = dict(os.environ, GT_BRIDGE_READ_KEY=key)
    if args.dry_run:
        say("Would check MT5:  " + " ".join(bridge_command(script, symbol, allow, port, check=True)))
        say("Would allow only %s through the firewall:  %s" % (allow, " ".join(firewall_commands(allow, port)[1])))
        say("Would start:      " + " ".join(bridge_command(script, symbol, allow, port)) + "   (the key goes in the environment)")
        return 0
    # Every start: a bridge must never run against an account that is not a demo.
    say("\nAsking MT5 what it returns (read only: nothing is sent to the broker):")
    say("-" * 60)
    code, shown = run_check(bridge_command(script, symbol, allow, port, check=True), env)
    say("-" * 60)
    if code != 0:
        die("the check failed. Is MetaTrader 5 open and logged in to the DEMO account, with Algo Trading switched on? "
            "Read the lines above for what MT5 said.")
    kind = account_kind(shown)
    if kind != "demo":
        die("MT5 says this account is %s, not demo. This terminal is for demo accounts only. "
            "Log in to your demo account in MT5 and run this again." % (kind or "not reported"))
    say("MT5 reports a demo account and prices for %s." % symbol)
    if not test_double:
        set_firewall(allow, port)
    else:
        say("(test double: no firewall change)")
    mine = lan_address()
    say("\nOn the Mac, the bridge address is:  http://%s:%d" % (mine or "THIS_LAPTOPS_ADDRESS", port))
    say("Leave this window open. Ctrl+C stops the bridge.\n")
    return run_until_stopped(bridge_command(script, symbol, allow, port), env)


# ---- the Mac: the backend and the dashboard -------------------------------------------------------------

def ensure_venv(python: str, venv: Path) -> Path:
    exe = venv_python(venv)
    if not exe.is_file():
        say("Making a private Python environment in %s (once)." % venv)
        if subprocess.run([python, "-m", "venv", str(venv)]).returncode != 0:
            die("could not make the environment. On some systems the venv package must be installed first.")
    return exe


def backend_installed(py: Path, backend: Path) -> bool:
    marker = HOME / "backend.installed"
    pyproject = backend / "pyproject.toml"
    digest = hashlib.sha256(pyproject.read_bytes()).hexdigest()
    if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != digest:
        return False
    return subprocess.run([str(py), "-c", "import goldterm, uvicorn, websockets"], capture_output=True).returncode == 0


def install_backend(py: Path, backend: Path) -> None:
    if backend_installed(py, backend):
        return
    say("Installing the backend (about a minute, once).")
    done = subprocess.run([str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-e", "%s[ws]" % backend])
    if done.returncode != 0:
        die("pip could not install the backend. Scroll up for the reason (often: no internet, or Python older than 3.11).")
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "backend.installed").write_text(hashlib.sha256((backend / "pyproject.toml").read_bytes()).hexdigest() + "\n", encoding="utf-8")


def ensure_dashboard(frontend: Path, rebuild: bool, build: bool = True) -> Optional[Path]:
    dist = frontend / "dist"
    if (dist / "index.html").is_file() and not rebuild:
        return dist
    npm = shutil.which("npm") if build else None
    if not npm:
        say("The dashboard is not built and Node.js is not installed, so only the API will run. "
            "Install Node 20.19 or newer from nodejs.org, or use a copy of the project that already contains frontend/dist.")
        return dist if (dist / "index.html").is_file() else None
    say("Building the dashboard (a few minutes the first time).")
    for step in ([npm, "install"], [npm, "run", "build"]):
        if subprocess.run(step, cwd=str(frontend)).returncode != 0:
            die("`%s` failed. Scroll up for the reason." % " ".join(step[1:]))
    return dist if (dist / "index.html").is_file() else None


def terminal_settings(args: argparse.Namespace) -> Dict[str, str]:
    """The saved settings, with this run's answers filled in, validated, and written back."""
    file = HOME / "terminal.settings"
    values = read_settings(file)
    if not values.get("GT_ADMIN_TOKEN") or len(values["GT_ADMIN_TOKEN"]) < MIN_TOKEN_LENGTH:
        values["GT_ADMIN_TOKEN"] = secrets.token_urlsafe(24)
        say("Made an admin token. It is kept in %s; `python3 gold.py token` shows it when you need it." % file)
    values["GT_SYMBOL"] = (args.symbol or values.get("GT_SYMBOL") or DEFAULT_SYMBOL).strip()

    url = args.bridge_url or values.get("GT_BRIDGE_URL", "")
    if args.no_bridge:
        write_settings(file, values)  # a saved bridge stays saved: this only leaves it out of this run
        return {name: value for name, value in values.items() if name not in ("GT_BRIDGE_URL", "GT_BRIDGE_READ_KEY")}
    if not url:
        say("\nThe Windows laptop prints its bridge address when it starts (it looks like http://192.168.1.20:%d)." % BRIDGE_PORT)
        url = ask("Bridge address (Enter to run without market data)", "")
    key = ""
    if args.key_file:
        key = Path(args.key_file).expanduser().read_text(encoding="utf-8")
    elif values.get("GT_BRIDGE_READ_KEY"):
        key = values["GT_BRIDGE_READ_KEY"]
    elif url:
        say("On the Windows laptop run `python gold.py key` and copy the line it shows.")
        key = ask("Bridge key (hidden as you type)", None, secret=True)
    if url:
        try:
            values["GT_BRIDGE_URL"] = valid_bridge_url(url)
            values["GT_BRIDGE_READ_KEY"] = valid_key(key)
        except ValueError as problem:
            die(str(problem))
    else:
        values.pop("GT_BRIDGE_URL", None)
        values.pop("GT_BRIDGE_READ_KEY", None)
        say("No bridge address: the dashboard will say there is no market data. Nothing is estimated or made up.")
    write_settings(file, values)
    return values


def backend_environment(values: Dict[str, str], dist: Optional[Path], port: int) -> Dict[str, str]:
    env = dict(os.environ)
    env.update({name: value for name, value in values.items() if name.startswith("GT_")})
    env["GT_DATABASE_URL"] = sqlite_url(HOME / "goldterm.db")
    if dist is not None:
        env["GT_FRONTEND_DIR"] = str(dist)
    if port != BACKEND_PORT:
        env["GT_ALLOWED_ORIGINS"] = "http://127.0.0.1:%d,http://localhost:%d" % (port, port)
    return env


def backend_command(py: Path, port: int) -> List[str]:
    return [str(py), "-m", "uvicorn", "goldterm.app:create_app", "--factory", "--host", "127.0.0.1", "--port", str(port)]


def wait_for_health(port: int, proc: subprocess.Popen, seconds: int = 45) -> Optional[dict]:
    import json
    import urllib.request
    deadline = time.time() + seconds
    while time.time() < deadline and proc.poll() is None:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=2) as reply:
                return json.loads(reply.read().decode("utf-8"))
        except Exception:
            time.sleep(0.5)
    return None


def cmd_terminal(args: argparse.Namespace) -> int:
    backend, frontend = HERE / "backend", HERE / "frontend"
    if not (backend / "pyproject.toml").is_file():
        die("the backend folder was not found next to gold.py. Run this from the terminal folder of the project.")
    python = sys.executable if args.no_venv else find_python()
    if python is None:
        die("Python %d.%d or newer is needed and none was found. Install Python 3.12 from python.org (or `brew install python@3.12`)." % MIN_PYTHON)
    if args.no_venv:
        if python_version(python) is None or python_version(python) < MIN_PYTHON:  # type: ignore[operator]
            die("this Python is older than %d.%d" % MIN_PYTHON)
        py = Path(python)
    else:
        py = ensure_venv(python, HOME / "venv")
    install_backend(py, backend)
    dist = ensure_dashboard(frontend, args.build, build=not args.no_build)
    values = terminal_settings(args)

    port = args.port
    say("\nStarting the backend on http://127.0.0.1:%d  (paper trading; nothing here can place an order)." % port)
    env = backend_environment(values, dist, port)
    proc = subprocess.Popen(backend_command(py, port), env=env, cwd=str(backend))
    awake = keep_awake(proc.pid)
    try:
        health = wait_for_health(port, proc)
        if health is None:
            proc.terminate()
            die("the backend did not start. Scroll up for the reason (often: the port %d is already in use)." % port)
        market = (health.get("market_data") or {}).get("status", "unknown")
        say("Backend is up. Market data: %s%s" % (market, "" if market == "ok" else " (it can take a few seconds after the bridge connects)"))
        say("Macro data: %s%s" % ((health.get("macro") or {}).get("status", "unknown"),
                                  " (run `python3 gold.py macro` to choose a source)" if (health.get("macro") or {}).get("status") == "not_configured" else ""))
        if dist is not None:
            say("Dashboard: http://127.0.0.1:%d/" % port)
            if not args.no_browser:
                webbrowser.open("http://127.0.0.1:%d/" % port)
        else:
            say("API only: http://127.0.0.1:%d/docs" % port)
        say("The admin token is needed only for actions that change things (releasing the kill switch, a manual sync): `python3 gold.py token`.")
        say("Leave this window open. Ctrl+C stops it.\n")
        return proc.wait()
    except KeyboardInterrupt:
        say("\nStopping.")
        stop_child(proc)
        return 0
    finally:
        if awake:
            awake.terminate()


# ---- small commands -----------------------------------------------------------------------------------

def cmd_address(args: argparse.Namespace) -> int:
    address = lan_address()
    if address is None:
        say("No network address found. Are you connected to the Wi-Fi?")
        return 1
    say("This computer's address on your Wi-Fi: %s" % address)
    say("Give this to the Windows laptop when it asks for the Mac's address.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    bridge, terminal = read_settings(HOME / "bridge.settings"), read_settings(HOME / "terminal.settings")
    yes = lambda flag: "yes" if flag else "no"  # noqa: E731
    say("Settings folder:        %s" % HOME)
    say("Bridge key made:        %s" % yes((HOME / "bridge.key").is_file()))
    say("Bridge allows only:     %s" % (bridge.get("allow_ip") or "(not set)"))
    say("Symbol:                 %s" % (terminal.get("GT_SYMBOL") or bridge.get("symbol") or DEFAULT_SYMBOL))
    say("Bridge address (Mac):   %s" % (terminal.get("GT_BRIDGE_URL") or "(not set)"))
    say("Bridge key saved (Mac): %s" % yes(bool(terminal.get("GT_BRIDGE_READ_KEY"))))
    say("Admin token made:       %s" % yes(bool(terminal.get("GT_ADMIN_TOKEN"))))
    say("Macro data from FRED:   %s (key saved: %s)" % ("on" if terminal.get("GT_MACRO_PROVIDER") == "fred" else "off",
                                                         yes(bool(terminal.get("GT_FRED_API_KEY")))))
    say("Economic calendar file: %s" % (terminal.get("GT_CALENDAR_FILE") or "(not set)"))
    say("Dashboard built:        %s" % yes((HERE / "frontend" / "dist" / "index.html").is_file()))
    say("Environment made:       %s" % yes(venv_python(HOME / "venv").is_file()))
    return 0


def cmd_macro(args: argparse.Namespace) -> int:
    """Choose the macro data. The FRED key is typed hidden and kept only in the local settings file."""
    file = HOME / "terminal.settings"
    values = read_settings(file)
    changed = False
    if args.no_fred:
        changed |= values.pop("GT_MACRO_PROVIDER", None) is not None
        changed |= values.pop("GT_FRED_API_KEY", None) is not None
    if args.fred:
        say("FRED is the St. Louis Fed's free data service. Make a free key on its website (fred.stlouisfed.org, "
            "My Account, API Keys). It is for you only: do not share it or paste it into chats.")
        try:
            values["GT_FRED_API_KEY"] = valid_fred_key(ask("FRED key (hidden as you type)", None, secret=True))
        except ValueError as problem:
            die(str(problem))
        values["GT_MACRO_PROVIDER"] = "fred"
        changed = True
    if args.calendar_file:
        path = Path(args.calendar_file).expanduser().resolve()
        if not path.is_file():
            die("there is no file at %s" % path)
        values["GT_CALENDAR_FILE"] = str(path)
        changed = True
    if args.no_calendar:
        changed |= values.pop("GT_CALENDAR_FILE", None) is not None
    if changed:
        try:
            write_settings(file, values)
        except ValueError as problem:
            die(str(problem))
        say("Saved. Restart `python3 gold.py terminal` for it to take effect.")
    say("Macro data from FRED:   %s" % ("on" if values.get("GT_MACRO_PROVIDER") == "fred" else "off"))
    say("FRED key saved:         %s" % ("yes" if values.get("GT_FRED_API_KEY") else "no"))
    say("Economic calendar file: %s" % (values.get("GT_CALENDAR_FILE") or "(not set)"))
    return 0


def cmd_key(args: argparse.Namespace) -> int:
    try:
        key = valid_key((HOME / "bridge.key").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        say("There is no bridge key yet. It is made the first time you run `bridge`.")
        return 1
    say("Bridge key (give it to the Mac when it asks; do not paste it into chats or messages):")
    say(key)
    return 0


def cmd_token(args: argparse.Namespace) -> int:
    token = read_settings(HOME / "terminal.settings").get("GT_ADMIN_TOKEN")
    if not token:
        say("There is no admin token yet. It is made the first time you run `terminal`.")
        return 1
    say("Admin token (type it into the dashboard's Settings page; do not paste it into chats or messages):")
    say(token)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gold.py", description="Gold Terminal launcher (see the top of this file).")
    sub = parser.add_subparsers(dest="command", required=True)

    bridge = sub.add_parser("bridge", help="Windows laptop: start the read-only MT5 bridge")
    bridge.add_argument("--allow-ip", help="the Mac's address on your Wi-Fi (remembered)")
    bridge.add_argument("--symbol", help="the broker's name for gold (default %s, remembered)" % DEFAULT_SYMBOL)
    bridge.add_argument("--port", type=int, default=BRIDGE_PORT)
    bridge.add_argument("--dry-run", action="store_true", help="show what would be done; change nothing")
    bridge.add_argument("--test-double", help=argparse.SUPPRESS)  # tests only: run this script instead of gt_bridge.py
    bridge.set_defaults(run=cmd_bridge)

    terminal = sub.add_parser("terminal", help="Mac: start the backend and the dashboard")
    terminal.add_argument("--bridge-url", help="address the Windows laptop printed, like http://192.168.1.20:8765 (remembered)")
    terminal.add_argument("--key-file", help="a copy of the bridge.key file from the Windows laptop, instead of pasting it")
    terminal.add_argument("--symbol", help="default %s (remembered)" % DEFAULT_SYMBOL)
    terminal.add_argument("--port", type=int, default=BACKEND_PORT)
    terminal.add_argument("--no-bridge", action="store_true", help="run without market data")
    terminal.add_argument("--no-browser", action="store_true", help="do not open the dashboard in the browser")
    terminal.add_argument("--no-venv", action="store_true", help="use the Python running this instead of making an environment")
    terminal.add_argument("--build", action="store_true", help="build the dashboard again even if it is built")
    terminal.add_argument("--no-build", action="store_true", help="never run npm")
    terminal.set_defaults(run=cmd_terminal)

    macro = sub.add_parser("macro", help="Mac: choose the macro data (FRED key, economic calendar file)")
    macro.add_argument("--fred", action="store_true", help="ask for a FRED key (typed hidden) and turn FRED on")
    macro.add_argument("--no-fred", action="store_true", help="turn FRED off and forget the key")
    macro.add_argument("--calendar-file", help="a CSV economic calendar you supply (format: docs/macro.md)")
    macro.add_argument("--no-calendar", action="store_true", help="stop using a calendar file")
    macro.set_defaults(run=cmd_macro)

    for name, func, text in (("address", cmd_address, "show this computer's address on your Wi-Fi"),
                             ("status", cmd_status, "show what is set up (never a secret)"),
                             ("key", cmd_key, "Windows laptop: show the bridge key"),
                             ("token", cmd_token, "show the admin token")):
        sub.add_parser(name, help=text).set_defaults(run=func)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.run(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
