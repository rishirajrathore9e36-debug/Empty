"""Writes the backend's OpenAPI document for the dashboard's generated types.

Usage: python3 terminal/scripts/export_openapi.py            (rewrite terminal/frontend/src/api/openapi.json)
       python3 terminal/scripts/export_openapi.py --check    (exit 1 if the committed file is out of date)
"""
import json
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))
TARGET = HERE.parent / "frontend" / "src" / "api" / "openapi.json"


def current() -> str:
    from goldterm.app import create_app
    from goldterm.config import Settings
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Settings(database_url="sqlite:///%s/x.db" % tmp))
        return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    text = current()
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text() != text:
            print("openapi.json is out of date: run python3 terminal/scripts/export_openapi.py")
            return 1
        print("openapi.json is up to date")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text)
    print("wrote", TARGET)
    return 0


if __name__ == "__main__":
    sys.exit(main())
