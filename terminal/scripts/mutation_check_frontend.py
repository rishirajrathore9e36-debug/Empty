"""Check that the dashboard's tests notice when the dashboard is broken.

Each entry below breaks one thing in the dashboard source (for example: makes the live-mode buttons
clickable, or lets an old price stay on screen after a failed call), runs the tests that should
notice, and puts the file back. A breakage that no test notices is reported as a survivor and the
script exits with 1.

    cd terminal/frontend && npm install     once
    python3 terminal/scripts/mutation_check_frontend.py [--from=N] [NAME_WORD ...]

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
    # The analysis the dashboard shows (Stage 5): a wrong, stale or invented number, or a mark on the wrong
    # candle or side of it, must be noticed. How the chart looks is checked in a real browser (smoke_dashboard.py).
    ("the Analysis page shows the old timeframe's numbers under the new name", "src/pages/Analysis.tsx",
     "const reply = one.data && one.data.timeframe === timeframe ? one.data : null;", "const reply = one.data;",
     ["tests/analysis.test.tsx"]),
    ("a reading that cannot be computed yet is shown as zero", "src/pages/Analysis.tsx",
     "const price = (n: number | null) => (n === null ? NOT_YET : fmtPrice(n, digits));",
     'const price = (n: number | null) => (n === null ? "0" : fmtPrice(n, digits));',
     ["tests/analysis.test.tsx"]),
    ("VWAP is shown for a timeframe that has none", "src/pages/Analysis.tsx",
     '{i.vwap.applicable ? price(i.vwap.value) : "Not reported on this timeframe"}', "{price(i.vwap.value)}",
     ["tests/analysis.test.tsx"]),
    ("a score that rounds to nothing is shown as -0.00", "src/lib/format.ts",
     'return rounded > 0 ? `+${text}` : rounded === 0 ? "0.00" : text;', "return rounded > 0 ? `+${text}` : text;",
     ["tests/lib.test.ts"]),
    ("the chart is given the old timeframe's analysis under the new name", "src/pages/LiveMarket.tsx",
     "const reply = analysis.data && analysis.data.timeframe === timeframe ? analysis.data : null;", "const reply = analysis.data;",
     ["tests/market.test.tsx"]),
    ("the analysis is requested before anything is chosen to draw", "src/pages/LiveMarket.tsx",
     "{ key: timeframe, enabled: anyChosen(choice) }", "{ key: timeframe, enabled: true }",
     ["tests/market.test.tsx"]),
    ("swings are drawn although they were not chosen", "src/pages/LiveMarket.tsx",
     "planOverlay(reply.overlay, shownTimes, choice)", "planOverlay(reply.overlay, shownTimes, { ...choice, swings: true })",
     ["tests/market.test.tsx"]),
    ("a mark is drawn for a candle that is not on the chart", "src/lib/overlay.ts",
     "if (!onChart.has(swing.time)) {", "if (false) {",
     ["tests/overlay.test.ts", "tests/market.test.tsx"]),
    ("a swing low is marked above its candle", "src/lib/overlay.ts",
     'position: swing.kind === "high" ? "aboveBar" : "belowBar",', 'position: swing.kind === "high" ? "belowBar" : "aboveBar",',
     ["tests/overlay.test.ts", "tests/market.test.tsx"]),
    ("an equal sweep looks like an ordinary one", "src/lib/overlay.ts",
     'text: sweep.of_equal_level ? "Equal sweep" : "Sweep",', 'text: "Sweep",',
     ["tests/overlay.test.ts", "tests/market.test.tsx"]),
    ("a break's line starts at the break instead of at the swing it broke", "src/lib/overlay.ts",
     "const from = firstAtOrAfter(shown, brk.swing_time);", "const from = firstAtOrAfter(shown, brk.time);",
     ["tests/overlay.test.ts", "tests/market.test.tsx"]),
    ("a bias with no score is accepted from the backend", "src/api/analysisTypes.ts",
     'if ((out.status === "ok") !== (out.score !== null)) throw new ContractError(', "if (false) throw new ContractError(",
     ["tests/analysisContract.test.ts", "tests/analysis.test.tsx"]),
    ("an average with the wrong number of values is accepted", "src/api/analysisTypes.ts",
     "if (parsed.length !== count) throw new ContractError(", "if (false) throw new ContractError(",
     ["tests/analysisContract.test.ts"]),
    ("an overlay that disagrees with its own candle count is accepted", "src/api/analysisTypes.ts",
     "if (overlay && overlay.times.length !== head.bars_used) {", "if (false) {",
     ["tests/analysisContract.test.ts"]),
    ("levels from a daily candle weeks old are called normal", "src/lib/overlay.ts",
     "export const NORMAL_DAYS_BACK = 4;", "export const NORMAL_DAYS_BACK = 400;",
     ["tests/overlay.test.ts", "tests/analysis.test.tsx", "tests/market.test.tsx"]),
    ("a weekend's distance to the daily candle is called out of date", "src/lib/overlay.ts",
     "export const NORMAL_DAYS_BACK = 4;", "export const NORMAL_DAYS_BACK = 2;",
     ["tests/overlay.test.ts", "tests/analysis.test.tsx", "tests/market.test.tsx"]),
    ("the day lines on the chart do not say how old they are", "src/lib/overlay.ts",
     'const age = levelsAreOld(l) ? ` (${l.days_back} days old)` : "";', 'const age = "";',
     ["tests/overlay.test.ts", "tests/market.test.tsx"]),
    ("the chart's out-of-date note is shown even when the levels are not drawn", "src/pages/LiveMarket.tsx",
     "{choice.levels && levelsAreOld(o.levels) ? (", "{levelsAreOld(o.levels) ? (",
     ["tests/market.test.tsx"]),
    ("the Analysis page does not say the previous day levels are out of date", "src/pages/Analysis.tsx",
     "{levelsAreOld(reply.levels) ? (", "{false ? (",
     ["tests/analysis.test.tsx"]),
    ("one day is written as 1 days", "src/lib/format.ts",
     'n === 1 ? "day" : "days"} before', '"days"} before',
     ["tests/lib.test.ts", "tests/analysis.test.tsx"]),
    ("the Analysis page is missing from the menu", "src/pages/registry.ts",
     '  { id: "analysis", path: "/analysis", label: "Analysis", stage: null, needs: "", willShow: [] },\n', "",
     ["tests/shell.test.tsx"]),
    # ---- Stage 6: the Macro page and its parsers
    ("an unavailable series may carry values", "src/api/macroTypes.ts",
     '    if (s.latest || s.previous || s.change !== null || s.history.length > 0) fail(at, "an unavailable series carries values");', "",
     ["tests/macroContract.test.ts"]),
    ("a history that stops short of the latest value is accepted", "src/api/macroTypes.ts",
     "    if (last.period !== s.latest.period || last.value !== s.latest.value) fail(at,", "    if (false) fail(at,",
     ["tests/macroContract.test.ts"]),
    ("a surprise that contradicts the figures is accepted", "src/api/macroTypes.ts",
     "  if (both && e.surprise !== ", "  if (false && e.surprise !== ",
     ["tests/macroContract.test.ts"]),
    ("an event that has not happened may have an actual value", "src/api/macroTypes.ts",
     "  if (!e.released && e.actual !== null) fail(", "  if (false) fail(",
     ["tests/macroContract.test.ts"]),
    ("a score may disagree with the bias", "src/api/macroTypes.ts",
     '  if ((r.bias === "insufficient_data") !== (r.score === null)) fail(', "  if (false) fail(",
     ["tests/macroContract.test.ts"]),
    ("a restriction may disagree with its active releases", "src/api/macroTypes.ts",
     '  if ((r.state === "restricted") !== (r.active.length > 0)) fail(', "  if (false) fail(",
     ["tests/macroContract.test.ts"]),
    ("the Macro page is not routed", "src/App.tsx",
     '    case "macro":\n      return <Macro />;\n', "",
     ["tests/macro.test.tsx"]),
    ("a macro endpoint is requested with POST", "src/api/endpoints.ts",
     'request("GET", "/api/macro/restriction"', 'request("POST", "/api/macro/restriction"',
     ["tests/guards.test.ts", "tests/macro.test.tsx"]),
    ("an unknown restriction reads as clear", "src/pages/Macro.tsx",
     '  unknown: { tone: "warn" as Tone, word: "unknown" },', '  unknown: { tone: "ok" as Tone, word: "clear" },',
     ["tests/macro.test.tsx"]),
    ("the note that unknown is not clear is hidden", "src/pages/Macro.tsx",
     '      {reply.state === "unknown" ? (', "      {false ? (",
     ["tests/macro.test.tsx"]),
    ("a stale series reads as current", "src/pages/Macro.tsx",
     '  stale: { tone: "warn", word: "stale" },', '  stale: { tone: "ok", word: "current" },',
     ["tests/macro.test.tsx"]),
    ("a missing actual is shown as a number", "src/pages/Macro.tsx",
     'e.released ? "not in the file" : "not released")', 'e.released ? "0" : "not released")',
     ["tests/macro.test.tsx"]),
    ("an unavailable series is shown with a number", "src/pages/Macro.tsx",
     '          <span className="text-mute">Unavailable</span>\n        )}\n      </td>\n      <td className="py-1.5 pr-3 tabular-nums">\n        {s.previous',
     '          <span className="text-mute">0</span>\n        )}\n      </td>\n      <td className="py-1.5 pr-3 tabular-nums">\n        {s.previous',
     ["tests/macro.test.tsx"]),
    ("the UTC time beside the local time is dropped", "src/pages/Macro.tsx",
     '      <div className="text-mute">{fmtIsoUtc(iso)}</div>\n', "",
     ["tests/macro.test.tsx"]),
    ("a bullish vote is shown as bearish", "src/pages/Macro.tsx",
     'vote > 0 ? "bullish" : vote < 0 ? "bearish"', 'vote > 0 ? "bearish" : vote < 0 ? "bullish"',
     ["tests/macro.test.tsx"]),
    ("a missing score is shown as zero", "src/pages/Macro.tsx",
     'reply.score === null ? "Not enough data" : fmtScore(reply.score)', "fmtScore(reply.score ?? 0)",
     ["tests/macro.test.tsx"]),
    ("the rejected calendar rows are not listed", "src/pages/Macro.tsx",
     "      {reply.calendar.rejected_total > 0 ? (", "      {false ? (",
     ["tests/macro.test.tsx"]),
    ("the list of what is not provided is hidden", "src/pages/Macro.tsx",
     "        {reply.not_provided.map((n) => (", "        {reply.not_provided.slice(0, 0).map((n) => (",
     ["tests/macro.test.tsx"]),
    ("the FRED notice is hidden", "src/pages/Macro.tsx",
     "      {reply.provider.notice ? (", "      {false ? (",
     ["tests/macro.test.tsx"]),
    ("any address becomes a link", "src/pages/Macro.tsx",
     "/^https:\\/\\/[^\\s]+$/.test(url)", "/^.+$/.test(url)",
     ["tests/macro.test.tsx", "tests/guards.test.ts"]),
    ("a change loses its plus sign", "src/lib/format.ts",
     'return n > 0 && text !== "0" ? `+${text}` : text === "-0" ? "0" : text;', "return text;",
     ["tests/lib.test.ts", "tests/macro.test.tsx"]),
    ("the UTC label is wrong", "src/lib/format.ts",
     '.slice(0, 16).replace("T", " ")} UTC`', '.slice(0, 16).replace("T", " ")} GMT`',
     ["tests/lib.test.ts", "tests/macro.test.tsx"]),
]


def main() -> int:
    if not (ROOT / "node_modules").is_dir():
        print("The dashboard's packages are not installed. Run: cd terminal/frontend && npm install")
        return 2
    problems = []
    # optional: --from=N skips the first N breakages; other words keep only the breakages whose name contains one of them
    start = next((int(a[7:]) for a in sys.argv[1:] if a.startswith("--from=")), 0)
    only = [a for a in sys.argv[1:] if not a.startswith("--from=")]
    chosen = [b for b in BREAKAGES[start:] if not only or any(w in b[0] for w in only)]
    for name, rel, old, new, tests in chosen:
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
        print(f"{len(problems)} of {len(chosen)} breakages were not caught: {problems}")
        return 1
    print(f"all {len(chosen)} breakages were caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())
