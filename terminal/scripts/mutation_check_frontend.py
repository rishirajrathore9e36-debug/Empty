"""Check that the dashboard's tests notice when the dashboard is broken.

Each entry below breaks one thing in the dashboard source (for example: makes the live-mode buttons
clickable, or lets an old price stay on screen after a failed call), runs the tests that should
notice, and puts the file back. A breakage that no test notices is reported as a survivor and the
script exits with 1.

    cd terminal/frontend && npm install     once
    python3 terminal/scripts/mutation_check_frontend.py

It edits files under terminal/frontend/src for a few minutes and restores each one afterwards. If the
run is killed halfway, check `git status` for a changed file and restore it with `git checkout`.
A pattern that no longer matches the source (because the code was reworded) is reported as SKIP and
counts as a failure: update the pattern.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "frontend"

# (what is broken, file, text to replace, replacement, tests that must fail)
BREAKAGES = [
    ("the live modes can be clicked", "src/pages/Settings.tsx",
     '                  type="button"\n                  disabled\n                  className="cursor-not-allowed border border-dashed',
     '                  type="button"\n                  className="cursor-not-allowed border border-dashed',
     ["tests/settings.test.tsx", "tests/guards.test.ts"]),
    ("the kill switch does not re-read the state after engaging", "src/components/KillSwitch.tsx",
     '      await api.engageKillSwitch("Engaged from the dashboard");\n      safety.refresh();',
     '      await api.engageKillSwitch("Engaged from the dashboard");',
     ["tests/killswitch.test.tsx"]),
    ("the poller keeps an old value after a failed call", "src/state/poller.ts",
     "data: keepData ? previous.data : null", "data: previous.data",
     ["tests/poller.test.tsx"]),
    ("the account is requested without a token", "src/pages/Overview.tsx",
     'enabled: token !== "", key: token', "enabled: true, key: token",
     ["tests/overview.test.tsx"]),
    ("a fresh price is drawn faded", "src/lib/status.ts",
     '    case "fresh":\n      return 1;', '    case "fresh":\n      return 0.9;',
     ["tests/overview.test.tsx"]),
    ("the stream starts from the beginning instead of where the history ended", "src/state/Activity.tsx",
     "          history.last_seq,\n", "          0,\n",
     ["tests/logs.test.tsx"]),
    ("market data events no longer refresh the connection state", "src/state/Live.tsx",
     'newest.type.startsWith("marketdata.")', 'newest.type.startsWith("marketdata_")',
     ["tests/killswitch.test.tsx"]),
    ("pause does nothing", "src/pages/SystemLogs.tsx",
     "setFrozen(frozen ? null : events)", "setFrozen(null)",
     ["tests/logs.test.tsx"]),
    ("the old timeframe's candles are drawn under the new name", "src/pages/LiveMarket.tsx",
     "candles.data && candles.data.timeframe === timeframe ? candles.data : null", "candles.data",
     ["tests/market.test.tsx"]),
    ("the admin token header is sent even when there is no token", "src/api/http.ts",
     'if (options.token) headers["X-Admin-Token"] = options.token;', 'headers["X-Admin-Token"] = options.token ?? "";',
     ["tests/http.test.ts", "tests/killswitch.test.tsx"]),
    ("candles out of time order are accepted", "src/api/types.ts",
     "if ((bars[i] as Bar).time <= (bars[i - 1] as Bar).time) throw", "if (false) throw",
     ["tests/contract.test.ts"]),
    ("the chart redraws everything when older history appears", "src/lib/bars.ts",
     '  if ((next[0] as ChartBar).time < first.time) return { kind: "reset" };\n', "",
     ["tests/lib.test.ts"]),
    ("a silent activity stream is never noticed", "src/lib/activityStream.ts",
     "this.watchdog = setTimeout(() => this.dropped(socket), this.opts.silenceMs ?? 45000);",
     "this.watchdog = null;",
     ["tests/activityStream.test.ts"]),
    ("pages that have no backend yet show a zero", "src/components/parts.tsx",
     '<div className="text-mute">Not available</div>', '<div className="text-mute">0</div>',
     ["tests/overview.test.tsx", "tests/shell.test.tsx"]),
    ("the chart's TradingView attribution is switched off", "src/components/Chart.tsx",
     "attributionLogo: true,", "attributionLogo: false,",
     ["tests/guards.test.ts"]),
]


def main() -> int:
    if not (ROOT / "node_modules").is_dir():
        print("The dashboard's packages are not installed. Run: cd terminal/frontend && npm install")
        return 2
    problems = []
    for name, rel, old, new, tests in BREAKAGES:
        path = ROOT / rel
        original = path.read_text(encoding="utf-8")
        if original.count(old) != 1:
            print(f"SKIP     {name}: the text to break was found {original.count(old)} times in {rel}")
            problems.append(name)
            continue
        try:
            path.write_text(original.replace(old, new), encoding="utf-8")
            run = subprocess.run(["npx", "vitest", "run", *tests], cwd=ROOT, capture_output=True, text=True,
                                 env={**os.environ, "DEBUG_PRINT_LIMIT": "0"}, timeout=300)
        finally:
            path.write_text(original, encoding="utf-8")
        if run.returncode != 0:
            failed = sum(1 for line in (run.stdout + run.stderr).splitlines() if line.strip().startswith("×"))
            print(f"CAUGHT   {name} ({failed} failing test{'s' if failed != 1 else ''})")
        else:
            print(f"SURVIVED {name}")
            problems.append(name)
    print()
    if problems:
        print(f"{len(problems)} of {len(BREAKAGES)} breakages were not caught: {problems}")
        return 1
    print(f"all {len(BREAKAGES)} breakages were caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
