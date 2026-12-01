#!/usr/bin/env python3
"""Record (or check) SHA-256 pins for the audited legacy scripts.

Run after you have re-audited a change to a legacy script:
    python3 terminal/scripts/pin_legacy.py            # rewrite pins.json
    python3 terminal/scripts/pin_legacy.py --check    # exit 1 if any script differs from its pin
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "terminal" / "backend"))

from goldterm.legacy.loader import LEGACY_FILES, PINS_PATH, sha256_bytes  # noqa: E402


def current_hashes():
    return {rel: sha256_bytes((ROOT / rel).read_bytes()) for rel in sorted(LEGACY_FILES.values())}


def git_commit():
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                             text=True, timeout=10)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="verify instead of writing")
    args = ap.parse_args()
    now = current_hashes()
    if args.check:
        pinned = json.loads(PINS_PATH.read_text(encoding="utf-8"))["files"]
        bad = [rel for rel in now if pinned.get(rel) != now[rel]]
        for rel in bad:
            print("DIFFERS: " + rel)
        print("ok: all %d pins match" % len(now) if not bad else "%d file(s) differ" % len(bad))
        return 1 if bad else 0
    doc = {"algorithm": "sha256", "source_commit": git_commit(), "files": now}
    PINS_PATH.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("wrote %s with %d pins (source commit %s)" % (PINS_PATH, len(now), doc["source_commit"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
