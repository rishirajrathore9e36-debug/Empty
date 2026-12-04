"""Write the licence notices for the libraries that end up inside the dashboard bundle.

The dashboard's JavaScript contains React, the scheduler that React uses, TradingView Lightweight
Charts and the small canvas helper that Lightweight Charts uses. Their licences ask that the notice
travels with copies of the code, and the minified bundle does not keep it. This script copies each
licence text from the installed package into frontend/public/THIRD-PARTY-NOTICES.txt, which Vite then
copies next to index.html.

    python3 terminal/scripts/third_party_notices.py          write the file
    python3 terminal/scripts/third_party_notices.py --check  fail if the file is out of date

It needs `npm install` to have been run in terminal/frontend first.
"""
import json
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
OUT = FRONTEND / "public" / "THIRD-PARTY-NOTICES.txt"

# The upstream NOTICE file of Lightweight Charts, which its licence says must be shown to users. The
# upstream text spells the copyright sign with a Cyrillic letter; this copy uses "(c)".
LWC_NOTICE = [
    "TradingView Lightweight Charts(TM)",
    "Copyright (c) 2025 TradingView, Inc. https://www.tradingview.com/",
]

# Runtime libraries that are inside the bundle, in the order they are listed.
BUNDLED = ["lightweight-charts", "fancy-canvas", "react", "react-dom", "scheduler"]

RULE = "=" * 78


def package(name: str) -> dict:
    path = FRONTEND / "node_modules" / name / "package.json"
    if not path.is_file():
        raise SystemExit(f"{name} is not installed. Run: cd terminal/frontend && npm install")
    return json.loads(path.read_text(encoding="utf-8"))


def licence_text(name: str) -> str:
    folder = FRONTEND / "node_modules" / name
    for candidate in sorted(folder.iterdir()):
        if candidate.name.upper().startswith(("LICENSE", "LICENCE")) and candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip("\n")
    return ""


def build() -> str:
    parts = [
        "THIRD-PARTY NOTICES",
        "",
        "The Gold Terminal dashboard in this folder contains the libraries listed below.",
        "Each library's licence text follows its name. This file is produced by",
        "terminal/scripts/third_party_notices.py from the installed packages.",
        "The tools used to build and test the dashboard are not part of it; they are listed in NOTICE.md.",
    ]
    for name in BUNDLED:
        meta = package(name)
        parts += ["", RULE, f"{name} {meta['version']}  ({meta.get('license', 'licence not declared')})", RULE, ""]
        if name == "lightweight-charts":
            parts += ["Attribution notice required by this licence:", ""] + ["    " + line for line in LWC_NOTICE] + [""]
        text = licence_text(name)
        if text:
            parts.append(text)
        else:
            author = meta.get("author")
            parts.append(f"This package declares the {meta.get('license')} licence in its package.json and ships no licence file.")
            if author:
                parts.append(f"Author as declared: {author}")
    return "\n".join(parts) + "\n"


def main() -> int:
    text = build()
    text = text.replace(chr(0x2014), "-")  # the repository keeps this character out of its text files
    if "--check" in sys.argv:
        current = OUT.read_text(encoding="utf-8") if OUT.is_file() else None
        if current != text:
            print("THIRD-PARTY-NOTICES.txt is out of date. Run: python3 terminal/scripts/third_party_notices.py")
            return 1
        print("THIRD-PARTY-NOTICES.txt is up to date")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(FRONTEND.parent)} ({len(text.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
