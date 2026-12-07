"""Architecture rules, enforced by reading the source (not by trusting anyone to remember them).

The agent can propose but must never be able to approve or submit, so it has no import path to
the risk engine, the execution service or the safety kernel. These tests fail if that changes.
"""
import ast
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "goldterm"

LEAVES = ["goldterm.agent", "goldterm.execution", "goldterm.risk", "goldterm.api", "goldterm.app",
          "goldterm.core"]
RULES = {
    # the AI side: no execution, no safety mutators, no risk engine, no database, no old scripts
    "goldterm.agent": ["goldterm.execution", "goldterm.safety", "goldterm.risk", "goldterm.api",
                       "goldterm.db", "goldterm.legacy", "goldterm.app", "goldterm.core"],
    # risk is independent of the AI and of execution
    "goldterm.risk": ["goldterm.agent", "goldterm.execution", "goldterm.api", "goldterm.app", "goldterm.core"],
    # the kernel is a leaf: it depends only on db, events, time and (for typing) config
    "goldterm.safety": LEAVES + ["goldterm.legacy"],
    "goldterm.execution": ["goldterm.agent", "goldterm.api", "goldterm.app"],
    "goldterm.events": LEAVES + ["goldterm.safety"],
    "goldterm.db": LEAVES + ["goldterm.safety", "goldterm.events"],
    "goldterm.legacy": LEAVES + ["goldterm.safety", "goldterm.db", "goldterm.events"],
    # market data reads prices and stores candles: it knows nothing of orders, risk, safety, the AI or the web layer
    "goldterm.marketdata": ["goldterm.agent", "goldterm.execution", "goldterm.risk", "goldterm.safety",
                            "goldterm.api", "goldterm.app", "goldterm.core", "goldterm.legacy"],
    # analysis is arithmetic on bars it is handed: no database, feed, clock, settings, web layer, AI or order side.
    # It cannot fetch a price or send anything, so what it reports can only come from the OHLC it was given.
    "goldterm.analysis": ["goldterm.agent", "goldterm.execution", "goldterm.risk", "goldterm.safety", "goldterm.api",
                          "goldterm.app", "goldterm.core", "goldterm.legacy", "goldterm.db", "goldterm.events",
                          "goldterm.marketdata", "goldterm.config", "goldterm.timeutil"],
}
DYNAMIC_CALLS = {"exec", "eval", "__import__", "compile"}
LOADER = "legacy/loader.py"


def module_of(root, path, pkg):
    parts = [pkg, *path.relative_to(root).with_suffix("").parts]
    is_package = parts[-1] == "__init__"
    if is_package:
        parts.pop()
    return ".".join(parts), is_package


def imports_of(path, module, is_package):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = module.split(".")
                if not is_package:
                    parts = parts[:-1]
                parts = parts[:len(parts) - (node.level - 1)]
                base = ".".join(parts)
                target = "%s.%s" % (base, node.module) if node.module else base
            else:
                target = node.module or ""
            found.add(target)
            found.update("%s.%s" % (target, a.name) for a in node.names)
    return found


def dynamic_uses(path):
    """Names of dynamic-code features used in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    used = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id in DYNAMIC_CALLS:
                used.add(fn.id)
            if isinstance(fn, ast.Attribute) and fn.attr in ("import_module", "insert", "append", "extend") \
                    and "sys.path" in ast.unparse(fn.value) + "." :
                used.add("sys.path edit" if fn.attr != "import_module" else "import_module")
            if isinstance(fn, ast.Attribute) and fn.attr == "import_module":
                used.add("import_module")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(n == "importlib" or n.startswith("importlib.") for n in names):
                used.add("importlib")
    return used


def scan(root, pkg, rules):
    problems = []
    for path in sorted(Path(root).rglob("*.py")):
        module, is_package = module_of(Path(root), path, pkg)
        for owner, forbidden in rules.items():
            if module == owner or module.startswith(owner + "."):
                for name in imports_of(path, module, is_package):
                    for bad in forbidden:
                        if name == bad or name.startswith(bad + "."):
                            problems.append("%s imports %s" % (module, name))
    return sorted(set(problems))


# ----------------------------------------------------------------- the scanner itself works
def test_the_scanner_catches_a_forbidden_import(tmp_path):
    pkg = tmp_path / "fake"
    (pkg / "agent").mkdir(parents=True)
    (pkg / "execution").mkdir()
    for d in (pkg, pkg / "agent", pkg / "execution"):
        (d / "__init__.py").write_text("")
    (pkg / "agent" / "bad.py").write_text("from fake.execution import place\n")
    (pkg / "agent" / "sneaky.py").write_text("from ..execution import place\n")
    (pkg / "agent" / "sneakier.py").write_text("from .. import execution\n")
    (pkg / "agent" / "fine.py").write_text("import json\n")
    rules = {"fake.agent": ["fake.execution"]}
    found = scan(pkg, "fake", rules)
    assert any("fake.agent.bad imports fake.execution" in p for p in found)
    assert any("fake.agent.sneaky imports" in p for p in found)
    assert any("fake.agent.sneakier imports" in p for p in found)
    assert not any("fine" in p for p in found)


def test_the_dynamic_code_detector_catches_each_trick(tmp_path):
    cases = {
        "a.py": "exec('x = 1')\n",
        "b.py": "eval('1')\n",
        "c.py": "__import__('os')\n",
        "d.py": "import importlib\n",
        "e.py": "import sys\nsys.path.insert(0, '/x')\n",
        "f.py": "from importlib import import_module\n",
    }
    for name, source in cases.items():
        (tmp_path / name).write_text(source)
        assert dynamic_uses(tmp_path / name), name
    (tmp_path / "ok.py").write_text("import json\nprint(json.dumps({}))\n")
    assert dynamic_uses(tmp_path / "ok.py") == set()


# ----------------------------------------------------------------- the real tree obeys the rules
def test_the_real_packages_respect_the_layering():
    assert scan(PKG, "goldterm", RULES) == []


def test_the_agent_package_has_no_way_to_load_code_dynamically():
    agent = PKG / "agent"
    if agent.exists():
        for path in agent.rglob("*.py"):
            assert dynamic_uses(path) == set(), path


def test_only_the_legacy_loader_may_compile_and_exec_or_touch_sys_path():
    offenders = {}
    for path in PKG.rglob("*.py"):
        used = dynamic_uses(path)
        if used:
            offenders[path.relative_to(PKG).as_posix()] = used
    assert set(offenders) <= {LOADER}, offenders
    assert offenders.get(LOADER) == {"exec", "compile"}


def test_legacy_scripts_are_not_imported_by_name_anywhere():
    for path in PKG.rglob("*.py"):
        module, is_package = module_of(PKG, path, "goldterm")
        for name in imports_of(path, module, is_package):
            assert not name.split(".")[0].startswith("trader"), (module, name)


def test_market_data_has_no_order_or_trade_vocabulary():
    banned = ("order_send", "order_check", "submit_order", "place_order", "guard_order_submission", "/v1/orders")
    for path in (PKG / "marketdata").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not [word for word in banned if word in text], path


def test_the_layering_rule_for_market_data_is_enforced(tmp_path):
    pkg = tmp_path / "fake"
    for d in ("marketdata", "execution"):
        (pkg / d).mkdir(parents=True)
        (pkg / d / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    (pkg / "marketdata" / "bad.py").write_text("from ..execution import place\n")
    found = scan(pkg, "fake", {"fake.marketdata": ["fake.execution"]})
    assert any("fake.marketdata.bad imports" in p for p in found)


def test_the_layering_rule_for_analysis_is_enforced_with_the_real_rules(tmp_path):
    pkg = tmp_path / "goldterm"
    names = ("analysis", "marketdata", "db", "execution", "agent")
    for d in names:
        (pkg / d).mkdir(parents=True)
        (pkg / d / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    (pkg / "config.py").write_text("")
    (pkg / "analysis" / "fine.py").write_text("import math\nfrom . import fine\n")
    (pkg / "analysis" / "feed.py").write_text("from goldterm.marketdata import read\n")
    (pkg / "analysis" / "store.py").write_text("from ..db import session\n")
    (pkg / "analysis" / "settings.py").write_text("from .. import config\n")
    (pkg / "analysis" / "orders.py").write_text("import goldterm.execution\n")
    found = scan(pkg, "goldterm", RULES)
    for module in ("feed", "store", "settings", "orders"):
        assert any("goldterm.analysis.%s imports" % module in p for p in found), module
    assert not any("analysis.fine" in p for p in found)


def test_the_ai_side_may_read_analysis_but_analysis_may_not_read_the_ai_side():
    assert "goldterm.analysis" not in RULES["goldterm.agent"]
    assert "goldterm.agent" in RULES["goldterm.analysis"]
