"""Load the audited legacy scripts, and only if their bytes are exactly the audited bytes.

The eleven original scripts are plain standard-library modules with no imports between them.
They are never edited. This loader is the only way the new code reaches them:
  * only names in LEGACY_FILES can be loaded (no arbitrary paths);
  * the file is read once, its SHA-256 is compared with pins.json, and exactly those bytes are
    compiled and executed (no window between check and use);
  * a changed script fails loudly until someone re-audits it and runs scripts/pin_legacy.py.

This is the one place in goldterm allowed to call compile() and exec().
"""
from __future__ import annotations

import hashlib
import json
import os
import types
from pathlib import Path
from typing import Dict, Optional, Tuple

LEGACY_FILES = {
    "scanner": "trader-scanner/scan.py",
    "news": "trader-news/news.py",
    "entry": "trader-entry/entry.py",
    "exit": "trader-exit/exit.py",
    "timemachine": "trader-timemachine/timemachine.py",
    "risk": "trader-risk/check.py",
    "budget": "trader-budget/size.py",
    "broker": "trader-broker/ticket.py",
    "alerts": "trader-alerts/alerts.py",
    "analyst": "trader-analyst/facts.py",
    "pelosi": "trader-pelosi/ptr.py",
}

PINS_PATH = Path(__file__).with_name("pins.json")
DEFAULT_ROOT = Path(__file__).resolve().parents[4]  # <repo>/terminal/backend/goldterm/legacy/loader.py

_loaded: Dict[Tuple[str, str], types.ModuleType] = {}


class LegacyError(Exception):
    pass


class UnknownLegacyModule(LegacyError):
    pass


class PinMismatch(LegacyError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_pins(path: Optional[Path] = None) -> dict:
    data = json.loads(Path(path or PINS_PATH).read_text(encoding="utf-8"))
    if data.get("algorithm") != "sha256" or not isinstance(data.get("files"), dict):
        raise LegacyError("pins file is malformed")
    return data


def default_root() -> Path:
    override = os.environ.get("GT_LEGACY_ROOT", "").strip()
    return Path(override) if override else DEFAULT_ROOT


def load_legacy(name: str, root: Optional[Path] = None, pins: Optional[dict] = None) -> types.ModuleType:
    if name not in LEGACY_FILES:
        raise UnknownLegacyModule("%r is not an audited legacy module; known: %s"
                                  % (name, ", ".join(sorted(LEGACY_FILES))))
    rel = LEGACY_FILES[name]
    base = Path(root if root is not None else default_root()).resolve()
    path = (base / rel).resolve()
    if base not in path.parents:
        raise LegacyError("%s resolves outside the legacy root" % rel)
    try:
        source = path.read_bytes()
    except OSError as exc:
        raise LegacyError("cannot read %s: %s" % (rel, exc)) from None
    pinned = (pins if pins is not None else load_pins())["files"].get(rel)
    actual = sha256_bytes(source)
    if pinned is None:
        raise PinMismatch("%s has no recorded pin" % rel)
    if actual != pinned:
        raise PinMismatch("%s has sha256 %s but the audited file was %s; re-audit it, then run "
                          "terminal/scripts/pin_legacy.py" % (rel, actual[:12], pinned[:12]))
    key = (str(path), actual)
    module = _loaded.get(key)
    if module is None:
        module = types.ModuleType("goldterm_legacy_" + name)
        module.__file__ = str(path)
        exec(compile(source, str(path), "exec", dont_inherit=True), module.__dict__)
        _loaded[key] = module
    return module
