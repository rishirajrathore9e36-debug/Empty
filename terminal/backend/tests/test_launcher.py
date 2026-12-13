"""The setup launcher (terminal/gold.py) for the two laptops.

Its steps that need a real Windows laptop (netsh, MetaTrader 5) cannot run here; everything that can
be decided without them is checked: what it accepts, what it refuses, what it writes and where, and
that no secret ever lands in a command line or in what it prints. scripts/smoke_launcher.py runs the
real processes end to end against the MT5 test double.
"""
import argparse
import ast
import importlib.util
import os
import shutil
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

TERMINAL = Path(__file__).resolve().parents[2]
GOLD = TERMINAL / "gold.py"
KEY = "k" * 64
TOKEN = "t" * 32


@pytest.fixture
def gold(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("gold_under_test", GOLD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "HOME", tmp_path / "home")
    return module


def terminal_args(**over):
    base = dict(bridge_url=None, key_file=None, symbol=None, no_bridge=False, port=8000)
    base.update(over)
    return argparse.Namespace(**base)


# ---- what it accepts -------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["192.168.1.20", "10.0.0.5", "172.16.4.9", "127.0.0.1", " 192.168.0.7 "])
def test_addresses_on_your_own_network_are_accepted(gold, text):
    assert gold.valid_private_ip(text) == text.strip()


@pytest.mark.parametrize("text", ["8.8.8.8", "0.0.0.0", "224.0.0.1", "192.168.1.256", "192.168.1.0/24", "my-mac", "", "1.2.3"])
def test_anything_else_is_refused_as_the_allowed_computer(gold, text):
    with pytest.raises(ValueError):
        gold.valid_private_ip(text)


def test_the_bridge_address_is_http_with_a_port_on_your_own_network(gold):
    assert gold.valid_bridge_url("http://192.168.1.20:8765") == "http://192.168.1.20:8765"
    assert gold.valid_bridge_url(" http://hp-laptop.local:9000/ignored/path?x=1 ") == "http://hp-laptop.local:9000"
    for bad in ["https://192.168.1.20:8765", "192.168.1.20:8765", "http://192.168.1.20", "http://192.168.1.20:abc",
                "http://8.8.8.8:8765", "http://:8765", "ftp://192.168.1.20:8765", "http://bad host:8765", ""]:
        with pytest.raises(ValueError):
            gold.valid_bridge_url(bad)


def test_a_key_must_be_long_and_without_spaces(gold):
    assert gold.valid_key("  " + KEY + "\n") == KEY
    for bad in ["", "short", "a" * 31, "a" * 20 + " " + "b" * 20]:
        with pytest.raises(ValueError):
            gold.valid_key(bad)


def test_new_secrets_are_long_and_never_repeat(gold):
    first, second = gold.new_secret(), gold.new_secret()
    assert len(first) == 64 and int(first, 16) >= 0 and first != second


# ---- what it writes ----------------------------------------------------------------------------------

def test_settings_round_trip_and_stay_on_one_line_each(gold, tmp_path):
    path = tmp_path / "dir" / "x.settings"
    gold.write_settings(path, {"A": "1", "B": "two words"})
    assert gold.read_settings(path) == {"A": "1", "B": "two words"}
    path.write_text("# a comment\n\nC=3\nnot a setting\nD = 4 \n", encoding="utf-8")
    assert gold.read_settings(path) == {"C": "3", "D": "4"}
    with pytest.raises(ValueError):
        gold.write_settings(path, {"A": "one\ntwo"})
    assert gold.read_settings(tmp_path / "missing") == {}


@pytest.mark.skipif(os.name == "nt", reason="Windows has no owner-only file mode")
def test_private_files_are_readable_only_by_you(gold, tmp_path):
    path = tmp_path / "secret"
    gold.write_private(path, "x\n")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    path.chmod(0o644)
    gold.write_private(path, "y\n")  # rewriting an existing, looser file tightens it
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and path.read_text() == "y\n"


def test_the_local_folder_is_ignored_by_git():
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    for name in ("bridge.key", "terminal.settings", "goldterm.db", "venv/bin/python"):
        probe = subprocess.run(["git", "check-ignore", "-q", "terminal/.gold/" + name], cwd=str(TERMINAL.parent),
                               capture_output=True)
        if probe.returncode == 128:
            pytest.skip("not inside a git checkout")
        assert probe.returncode == 0, "terminal/.gold/%s must be git-ignored: the folder holds the bridge key and the admin token" % name


# ---- the Windows laptop ------------------------------------------------------------------------------

def test_the_bridge_command_never_carries_the_key(gold):
    script = Path("C:/bridge/gt_bridge.py")
    run = gold.bridge_command(script, "XAUUSD-VIP", "192.168.1.20", 8765)
    assert run[run.index("--allow-ip") + 1] == "192.168.1.20" and run[run.index("--host") + 1] == "0.0.0.0"
    assert run[run.index("--symbols") + 1] == "XAUUSD-VIP" and run[run.index("--port") + 1] == "8765"
    check = gold.bridge_command(script, "XAUUSD-VIP", "192.168.1.20", check=True)
    assert "--check" in check and "--host" not in check and "--allow-ip" not in check
    assert not any(len(part) >= 32 and set(part) <= set("0123456789abcdef") for part in run + check)


def test_the_firewall_rule_opens_one_port_to_one_computer(gold):
    remove, add = gold.firewall_commands("192.168.1.20", 8765)
    assert remove[:3] == add[:3] == ["netsh", "advfirewall", "firewall"]
    assert "name=GoldTerminalBridge" in remove and "name=GoldTerminalBridge" in add
    assert {"dir=in", "action=allow", "protocol=TCP", "localport=8765", "remoteip=192.168.1.20"} <= set(add)
    assert not any("any" in part.lower() or "/" in part for part in add[3:])  # no "any" address, no subnet


def test_the_check_output_decides_whether_it_is_a_demo(gold):
    demo = "Account      : {'kind': 'demo', 'server': 'VTMarkets-Demo', 'login_masked': '***1234', 'currency': 'USD'}\n"
    assert gold.account_kind("MT5 terminal : connected=True\n" + demo + "RESULT: OK\n") == "demo"
    assert gold.account_kind(demo.replace("demo'", "real'", 1)) == "real"
    assert gold.account_kind(demo.replace("'kind': 'demo'", "'kind': 'unknown'")) == "unknown"
    assert gold.account_kind("Account      : account_info() returned nothing\n") is None
    assert gold.account_kind("") is None


def test_the_bridge_refuses_to_run_off_windows_but_a_dry_run_changes_nothing(gold, tmp_path, capsys):
    if os.name == "nt":
        pytest.skip("this checks the non-Windows refusal")
    with pytest.raises(SystemExit):
        gold.main(["bridge", "--allow-ip", "192.168.1.20"])
    assert "Windows laptop" in capsys.readouterr().err
    assert gold.main(["bridge", "--allow-ip", "192.168.1.20", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Would make a new key" in out and "remoteip=192.168.1.20" in out and "GT_BRIDGE_READ_KEY" not in out
    assert not (tmp_path / "home").exists(), "a dry run must not create files"


def test_a_symbol_or_address_that_is_not_one_stops_the_bridge(gold, capsys):
    with pytest.raises(SystemExit):
        gold.main(["bridge", "--dry-run", "--allow-ip", "8.8.8.8"])
    with pytest.raises(SystemExit):
        gold.main(["bridge", "--dry-run", "--allow-ip", "192.168.1.20", "--symbol", "XAU USD; rm -rf"])
    err = capsys.readouterr().err
    assert "not an address on your own network" in err and "does not look like a symbol" in err


# ---- the Mac ------------------------------------------------------------------------------------------

def test_the_first_run_makes_a_long_token_and_keeps_everything_private(gold, capsys):
    key_file = gold.HOME.parent / "copied.key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_text(KEY + "\n")
    values = gold.terminal_settings(terminal_args(bridge_url="http://192.168.1.20:8765", key_file=str(key_file)))
    assert values["GT_BRIDGE_URL"] == "http://192.168.1.20:8765" and values["GT_BRIDGE_READ_KEY"] == KEY
    assert values["GT_SYMBOL"] == "XAUUSD-VIP" and len(values["GT_ADMIN_TOKEN"]) >= 16
    saved = gold.HOME / "terminal.settings"
    if os.name != "nt":
        assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    shown = capsys.readouterr()
    for text in (shown.out, shown.err):
        assert KEY not in text and values["GT_ADMIN_TOKEN"] not in text


def test_the_second_run_reuses_what_it_saved_and_keeps_the_token(gold):
    key_file = gold.HOME.parent / "copied.key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_text(KEY)
    first = gold.terminal_settings(terminal_args(bridge_url="http://192.168.1.20:8765", key_file=str(key_file)))
    again = gold.terminal_settings(terminal_args())
    assert again == first
    moved = gold.terminal_settings(terminal_args(bridge_url="http://192.168.1.21:8765"))
    assert moved["GT_BRIDGE_URL"] == "http://192.168.1.21:8765" and moved["GT_ADMIN_TOKEN"] == first["GT_ADMIN_TOKEN"]
    assert moved["GT_BRIDGE_READ_KEY"] == KEY


def test_a_bad_address_or_key_stops_before_anything_is_saved(gold, tmp_path):
    short = tmp_path / "short.key"
    short.write_text("too short")
    with pytest.raises(SystemExit):
        gold.terminal_settings(terminal_args(bridge_url="http://192.168.1.20:8765", key_file=str(short)))
    good = tmp_path / "good.key"
    good.write_text(KEY)
    with pytest.raises(SystemExit):
        gold.terminal_settings(terminal_args(bridge_url="http://8.8.8.8:8765", key_file=str(good)))
    assert "GT_BRIDGE_URL" not in gold.read_settings(gold.HOME / "terminal.settings")


def test_no_bridge_leaves_market_data_out_of_this_run_but_keeps_what_was_saved(gold, tmp_path):
    good = tmp_path / "good.key"
    good.write_text(KEY)
    gold.terminal_settings(terminal_args(bridge_url="http://192.168.1.20:8765", key_file=str(good)))
    run = gold.terminal_settings(terminal_args(no_bridge=True))
    assert "GT_BRIDGE_URL" not in run and "GT_BRIDGE_READ_KEY" not in run and len(run["GT_ADMIN_TOKEN"]) >= 16
    kept = gold.read_settings(gold.HOME / "terminal.settings")
    assert kept["GT_BRIDGE_URL"] == "http://192.168.1.20:8765" and kept["GT_BRIDGE_READ_KEY"] == KEY


def test_an_empty_answer_to_the_bridge_question_means_no_market_data(gold, monkeypatch, capsys):
    monkeypatch.setattr(gold, "ask", lambda prompt, default=None, secret=False: "")
    values = gold.terminal_settings(terminal_args())
    assert "GT_BRIDGE_URL" not in values and "GT_BRIDGE_READ_KEY" not in values
    assert "nothing is estimated or made up" in capsys.readouterr().out.lower().replace("made up.", "made up")


def test_a_weak_saved_token_is_replaced(gold):
    gold.write_settings(gold.HOME / "terminal.settings", {"GT_ADMIN_TOKEN": "short"})
    values = gold.terminal_settings(terminal_args(no_bridge=True))
    assert len(values["GT_ADMIN_TOKEN"]) >= 16 and "GT_BRIDGE_URL" not in values


def test_the_backend_listens_only_on_this_computer_and_keeps_its_data_in_the_local_folder(gold, tmp_path):
    cmd = gold.backend_command(Path("/venv/bin/python"), 8000)
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1" and "0.0.0.0" not in cmd and "--factory" in cmd
    dist = tmp_path / "dist"
    env = gold.backend_environment({"GT_BRIDGE_READ_KEY": KEY, "GT_ADMIN_TOKEN": TOKEN, "GT_SYMBOL": "XAUUSD-VIP",
                                    "NOT_OURS": "x"}, dist, 8000)
    assert env["GT_DATABASE_URL"].startswith("sqlite:///") and str(gold.HOME.resolve().as_posix()) in env["GT_DATABASE_URL"]
    assert env["GT_FRONTEND_DIR"] == str(dist) and env["GT_BRIDGE_READ_KEY"] == KEY and "NOT_OURS" not in env
    assert "GT_ALLOWED_ORIGINS" not in env  # the default already covers port 8000
    other = gold.backend_environment({}, None, 8123)
    assert "GT_FRONTEND_DIR" not in other and "127.0.0.1:8123" in other["GT_ALLOWED_ORIGINS"]


def test_the_launcher_has_no_way_to_switch_live_trading_on():
    text = GOLD.read_text(encoding="utf-8")
    import re
    for pattern in (r"ALLOW_LIVE", r"live_mode", r"\barm\b", r"kill_switch", r"/api/safety", r"/api/mode"):
        assert not re.search(pattern, text, re.I), pattern


# ---- the small commands -----------------------------------------------------------------------------------

def test_status_never_shows_a_secret_and_key_and_token_show_them_only_on_request(gold, capsys, tmp_path):
    good = tmp_path / "good.key"
    good.write_text(KEY)
    values = gold.terminal_settings(terminal_args(bridge_url="http://192.168.1.20:8765", key_file=str(good)))
    gold.write_private(gold.HOME / "bridge.key", KEY + "\n")
    capsys.readouterr()
    assert gold.main(["status"]) == 0
    status = capsys.readouterr().out
    assert KEY not in status and values["GT_ADMIN_TOKEN"] not in status
    assert "http://192.168.1.20:8765" in status and "Admin token made:       yes" in status
    assert gold.main(["token"]) == 0 and values["GT_ADMIN_TOKEN"] in capsys.readouterr().out
    assert gold.main(["key"]) == 0 and KEY in capsys.readouterr().out


FRED = "abcdef0123456789abcdef0123456789"  # 32 lowercase letters and digits, made up for the tests


def test_a_fred_key_is_32_lowercase_letters_and_digits_and_a_wrong_one_is_never_echoed(gold):
    assert gold.valid_fred_key("  " + FRED + "\n") == FRED
    for bad in ["", "short", FRED.upper(), FRED + "a", FRED[:-1], FRED[:-1] + "-", FRED[:10] + " " + FRED[11:]]:
        with pytest.raises(ValueError) as caught:
            gold.valid_fred_key(bad)
        assert bad.strip() == "" or bad.strip() not in str(caught.value)


def test_macro_fred_asks_for_the_key_hidden_and_keeps_it_only_in_the_private_settings(gold, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(gold, "ask", lambda prompt, default=None, secret=False: asked.append(secret) or FRED)
    assert gold.main(["macro", "--fred"]) == 0
    out = capsys.readouterr()
    assert asked == [True]
    assert FRED not in out.out and FRED not in out.err
    file = gold.HOME / "terminal.settings"
    assert gold.read_settings(file)["GT_FRED_API_KEY"] == FRED and gold.read_settings(file)["GT_MACRO_PROVIDER"] == "fred"
    assert "Macro data from FRED:   on" in out.out and "FRED key saved:         yes" in out.out
    if os.name != "nt":
        assert stat.S_IMODE(file.stat().st_mode) == 0o600


def test_a_wrong_fred_key_stops_the_command_and_saves_nothing(gold, monkeypatch, capsys):
    monkeypatch.setattr(gold, "ask", lambda prompt, default=None, secret=False: "not-a-key-" + "x" * 30)
    with pytest.raises(SystemExit):
        gold.main(["macro", "--fred"])
    out = capsys.readouterr()
    assert "not-a-key" not in out.out + out.err
    assert not (gold.HOME / "terminal.settings").exists()


def test_the_calendar_file_must_exist_and_is_saved_as_a_full_path(gold, tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        gold.main(["macro", "--calendar-file", str(tmp_path / "missing.csv")])
    assert not (gold.HOME / "terminal.settings").exists()
    calendar = tmp_path / "cal.csv"
    calendar.write_text("release_time_utc,name,impact\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # a short name is turned into a full path, so the backend finds it from anywhere
    assert gold.main(["macro", "--calendar-file", "cal.csv"]) == 0
    assert gold.read_settings(gold.HOME / "terminal.settings")["GT_CALENDAR_FILE"] == str(calendar.resolve())
    assert "Economic calendar file: %s" % calendar.resolve() in capsys.readouterr().out


def test_macro_can_be_turned_off_again_and_forgets_the_key(gold, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(gold, "ask", lambda prompt, default=None, secret=False: FRED)
    calendar = tmp_path / "cal.csv"
    calendar.write_text("release_time_utc,name,impact\n", encoding="utf-8")
    gold.main(["macro", "--fred", "--calendar-file", str(calendar)])
    gold.main(["macro", "--no-fred"])
    saved = gold.read_settings(gold.HOME / "terminal.settings")
    assert "GT_FRED_API_KEY" not in saved and "GT_MACRO_PROVIDER" not in saved and "GT_CALENDAR_FILE" in saved
    gold.main(["macro", "--no-calendar"])
    assert "GT_CALENDAR_FILE" not in gold.read_settings(gold.HOME / "terminal.settings")
    out = capsys.readouterr().out
    assert FRED not in out and "FRED key saved:         no" in out


def test_with_no_option_macro_only_reports_and_changes_nothing(gold, capsys):
    assert gold.main(["macro"]) == 0
    out = capsys.readouterr().out
    assert "Macro data from FRED:   off" in out and "(not set)" in out
    assert not (gold.HOME / "terminal.settings").exists()


def test_the_macro_choices_survive_the_next_terminal_run_and_reach_the_backend_without_a_command_line_secret(gold, monkeypatch, tmp_path):
    monkeypatch.setattr(gold, "ask", lambda prompt, default=None, secret=False: FRED)
    gold.main(["macro", "--fred"])
    values = gold.terminal_settings(terminal_args(no_bridge=True))
    assert values["GT_FRED_API_KEY"] == FRED and values["GT_MACRO_PROVIDER"] == "fred"
    again = gold.terminal_settings(terminal_args(no_bridge=True))
    assert again["GT_FRED_API_KEY"] == FRED and again["GT_ADMIN_TOKEN"] == values["GT_ADMIN_TOKEN"]
    env = gold.backend_environment(again, None, 8000)
    assert env["GT_FRED_API_KEY"] == FRED and env["GT_MACRO_PROVIDER"] == "fred"
    assert not any(FRED in part for part in gold.backend_command(Path(sys.executable), 8000))


def test_status_says_whether_fred_is_on_and_never_shows_the_key(gold, monkeypatch, capsys):
    monkeypatch.setattr(gold, "ask", lambda prompt, default=None, secret=False: FRED)
    gold.main(["macro", "--fred"])
    capsys.readouterr()
    assert gold.main(["status"]) == 0
    out = capsys.readouterr().out
    assert FRED not in out and "Macro data from FRED:   on (key saved: yes)" in out


def test_key_and_token_say_so_when_there_are_none(gold, capsys):
    assert gold.main(["key"]) == 1 and gold.main(["token"]) == 1
    out = capsys.readouterr().out
    assert "no bridge key yet" in out and "no admin token yet" in out


def test_the_address_is_found_without_sending_anything(gold, monkeypatch):
    class Probe:
        def __init__(self, address=None):
            self.address = address

        def connect(self, target):
            if self.address is None:
                raise OSError("no network")

        def getsockname(self):
            return (self.address, 0)

        def close(self):
            pass

    for address, expected in (("192.168.1.5", "192.168.1.5"), ("127.0.0.1", None), (None, None)):
        monkeypatch.setattr(gold.socket, "socket", lambda *a, _address=address, **k: Probe(_address))
        assert gold.lan_address() == expected


def test_a_python_new_enough_for_the_backend_is_found(gold):
    found = gold.find_python()
    assert found is not None and gold.python_version(found) >= gold.MIN_PYTHON


# ---- the file itself ------------------------------------------------------------------------------------

def test_the_launcher_uses_only_the_standard_library():
    """It must run on a laptop where nothing has been installed yet."""
    tree = ast.parse(GOLD.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            imported.add((node.module or "").split(".")[0])
    # MetaTrader5 is imported inside a try to see whether it is installed; ctypes is standard.
    assert imported - set(sys.stdlib_module_names) == {"MetaTrader5"}, imported


def test_the_launcher_parses_as_python_3_8_so_an_old_system_python_can_start_it():
    ast.parse(GOLD.read_text(encoding="utf-8"), feature_version=(3, 8))
    text = GOLD.read_text(encoding="utf-8")
    for newer in ("removeprefix", "removesuffix", "match ", "|= {", "list[", "dict[", "tuple["):
        assert newer not in text, newer


def test_the_launcher_has_no_hardcoded_secret_and_no_em_dash():
    text = GOLD.read_text(encoding="utf-8")
    assert "\u2014" not in text
    import re
    assert not re.search(r"['\"][0-9a-f]{32,}['\"]", text)
