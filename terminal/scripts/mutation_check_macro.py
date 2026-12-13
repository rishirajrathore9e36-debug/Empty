"""Break each rule of the Stage 6 macro code in a scratch copy and check that the tests notice.

Usage: python3 terminal/scripts/mutation_check_macro.py [--dry] [--shard=I/N] [NAME_SUBSTRING ...]
  --dry         only check that every mutation still matches the source exactly once
  --shard=I/N   run every Nth mutation starting at I (shard 0/1000 reruns only the first one)
  names         run only the mutations whose name contains one of the given words

Each mutation changes one expression the way a plausible bug would (a threshold that is not inclusive, a sign
flipped, a stale value allowed to vote, a key left in an error message, a "clear" where the calendar is unknown)
and runs only the macro tests. A mutation that no longer matches the source exactly once is reported as BAD
MUTATION: the code moved, so update the old/new strings below. A SURVIVED line means a rule has no test that
pins it. The intruder files are added to the macro package (or, for the agent, to a new package) and must be
refused by the architecture tests.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
SCR = pathlib.Path(tempfile.gettempdir()) / ("goldterm-mutation-check-macro-%d" % os.getpid())

TESTS = ["tests/test_macro_bias.py", "tests/test_macro_restrictions.py", "tests/test_macro_calendar_file.py",
         "tests/test_macro_fred.py", "tests/test_macro_service.py", "tests/test_macro_wiring.py",
         "tests/test_config_macro.py", "tests/test_api_macro.py", "tests/test_layering.py", "tests/test_api.py"]

BIAS = "goldterm/macro/bias.py"
RES = "goldterm/macro/restrictions.py"
CAL = "goldterm/macro/providers/calendar_file.py"
FRED = "goldterm/macro/providers/fred.py"
BASE = "goldterm/macro/providers/base.py"
SVC = "goldterm/macro/service.py"
API = "goldterm/api/macro.py"
CFG = "goldterm/config.py"
CORE = "goldterm/core.py"

MUTATIONS = [
    # ---------------------------------------------------------------- bias rules
    ("a fall that is exactly the threshold is not bullish", BIAS, "vote = 1 if delta <= -threshold else", "vote = 1 if delta < -threshold else"),
    ("a rise that is exactly the threshold is not bearish", BIAS, "else -1 if delta >= threshold else 0", "else -1 if delta > threshold else 0"),
    ("falling yields read bearish", BIAS, "vote = 1 if delta <= -threshold else -1 if delta >= threshold else 0",
     "vote = 1 if delta >= threshold else -1 if delta <= -threshold else 0"),
    ("the dollar change is not a percentage", BIAS, "delta = delta / abs(earlier.value) * 100.0", "delta = delta / abs(earlier.value)"),
    ("the dollar is read in percentage points", BIAS, "cfg.dollar_pct, True, cfg)", "cfg.dollar_pct, False, cfg)"),
    ("the policy rule uses the real yield threshold", BIAS, "cfg.policy_pp, False, cfg)", "cfg.real_yield_pp, False, cfg)"),
    ("the two-year yield uses the real yield threshold", BIAS,
     'series.get("us2y"), cfg.rates_days, cfg.nominal_yield_pp,', 'series.get("us2y"), cfg.rates_days, cfg.real_yield_pp,'),
    ("a comparison point of any age is accepted", BIAS, "if (latest.day - earlier.day).days > days + slack:", "if False:"),
    ("a stale series may vote", BIAS, "if series is None or not series.usable:", "if series is None:"),
    ("one bullish member makes the rates family bullish", BIAS, "if all(v == 1 for v in votes):", "if any(v == 1 for v in votes):"),
    ("a stale calendar may give surprise votes", BIAS, "if calendar is None or calendar.state != OK:", "if calendar is None:"),
    ("releases older than the window count", BIAS, "if since <= e.release_time <= now and", "if e.release_time <= now and"),
    ("releases that have not happened yet count", BIAS, "if since <= e.release_time <= now and", "if since <= e.release_time and"),
    ("a higher unemployment rate is bearish", BIAS, '"unemployment": +1,', '"unemployment": -1,'),
    ("hotter CPI is bullish", BIAS, '_SURPRISE_SIGN = {"cpi": -1,', '_SURPRISE_SIGN = {"cpi": +1,'),
    ("a release in line with the forecast counts as a surprise", BIAS,
     "vote = 0 if diff == 0 else (sign if diff > 0 else -sign)", "vote = sign if diff >= 0 else -sign"),
    ("a surprise below the forecast reads like one above", BIAS,
     "vote = 0 if diff == 0 else (sign if diff > 0 else -sign)", "vote = 0 if diff == 0 else sign"),
    ("an even split of surprises is bullish", BIAS, "vote = 1 if net > 0 else -1 if net < 0 else 0", "vote = 1 if net >= 0 else -1 if net < 0 else 0"),
    ("one voting family is enough", BIAS, "if len(voting) < cfg.min_families:", "if len(voting) < cfg.min_families - 1:"),
    ("two voting families are not enough", BIAS, "if len(voting) < cfg.min_families:", "if len(voting) <= cfg.min_families:"),
    ("the weights are ignored", BIAS, "score = sum(v.vote * v.weight for v in voting) / total", "score = sum(v.vote for v in voting) / len(voting)"),
    ("a score at the threshold is neutral", BIAS, "bias = BULLISH if score >= cfg.threshold else", "bias = BULLISH if score > cfg.threshold else"),
    ("a score at minus the threshold is neutral", BIAS, "else BEARISH if score <= -cfg.threshold else NEUTRAL", "else BEARISH if score < -cfg.threshold else NEUTRAL"),
    ("the missing topics are not listed", BIAS, "for tid, title, why in MISSING_TOPICS:", "for tid, title, why in ():"),
    ("the bias accepts a threshold above one", BIAS, "if not 0 < self.threshold <= 1:", "if not 0 < self.threshold <= 100:"),
    ("an event that is exactly now is not upcoming", BIAS, "now <= e.release_time <= end and", "now < e.release_time <= end and"),
    ("an event at exactly the horizon is not upcoming", BIAS, "now <= e.release_time <= end and", "now <= e.release_time < end and"),
    ("upcoming events ignore their impact", BIAS, "and e.impact in impacts)", "and True)"),
    # ---------------------------------------------------------------- news window
    ("the window opens one minute late", RES, "e.release_time - before <= now <=", "e.release_time - before < now <="),
    ("the window closes one minute early", RES, "<= now <= e.release_time + after)", "<= now < e.release_time + after)"),
    ("every impact restricts", RES, "if event.impact not in cfg.impacts:", "if False:"),
    ("the category filter is ignored", RES, "return not cfg.categories or event.category in cfg.categories", "return True"),
    ("a missing calendar is clear", RES, 'return result(UNKNOWN, "No economic calendar is configured, so scheduled releases cannot be checked.")',
     'return result(CLEAR, "No economic calendar is configured, so scheduled releases cannot be checked.")'),
    ("a stale or unavailable calendar can be clear", RES, "    if calendar.state != OK:\n", "    if False:\n"),
    ("unreadable calendar rows are ignored", RES, "    if calendar.rejected:\n", "    if False:\n"),
    ("a calendar that ends early is clear", RES, "if covers is None or covers < now + timedelta(hours=cfg.horizon_hours):", "if False:"),
    ("a calendar ending exactly at the horizon is unknown", RES, "covers < now + timedelta(hours=cfg.horizon_hours)", "covers <= now + timedelta(hours=cfg.horizon_hours)"),
    ("the window end is the earliest one", RES, "until = max((e.release_time + after for e in active), default=None)", "until = min((e.release_time + after for e in active), default=None)"),
    ("a bad news window is accepted", RES, "if not 0 <= self.before_minutes <= 720 or not 0 <= self.after_minutes <= 720:", "if False:"),
    ("an empty impact list is accepted", RES, "if not self.impacts or any(i not in IMPACTS for i in self.impacts):", "if any(i not in IMPACTS for i in self.impacts):"),
    # ---------------------------------------------------------------- calendar file
    ("a time without a zone is assumed to be UTC", CAL, "if moment.tzinfo is None or moment.utcoffset() is None:", "if False:"),
    ("Z means an hour off", CAL, 'candidate = raw[:-1] + "+00:00" if', 'candidate = raw[:-1] + "+01:00" if'),
    ("any impact is accepted", CAL, "if impact not in FILE_IMPACTS:", "if False:"),
    ("any category is accepted", CAL, "if category not in EVENT_CATEGORIES:", "if False:"),
    ("a repeated release is kept", CAL, "if key in seen:", "if False:"),
    ("rows with extra values are kept", CAL, "if None in row:", "if False:"),
    ("a missing header column is tolerated", CAL, "    if missing:\n", "    if False:\n"),
    ("non-finite numbers are accepted", CAL, "    if not is_finite(value):\n        raise MacroError(\"%s %r is not a finite", "    if False:\n        raise MacroError(\"%s %r is not a finite"),
    ("a file without rows is available", CAL, "        if not events:\n", "        if False:\n"),
    ("an old file is not stale", CAL, "if age > self._max_age:", "if False:"),
    ("a file exactly at the age limit is stale", CAL, "if age > self._max_age:", "if age >= self._max_age:"),
    ("the file is parsed on every call", CAL, "if stamp != self._stamp or self._parsed is None:", "if True:"),
    ("a changed file is not read again", CAL, "if stamp != self._stamp or self._parsed is None:", "if self._parsed is None:"),
    ("a huge file is read", CAL, "if info.st_size > MAX_BYTES:", "if False:"),
    # ---------------------------------------------------------------- FRED reader
    ("an error status is read as data", FRED, "        if status != 200:\n", "        if False:\n"),
    ("a future date is accepted", FRED, "if obs.day > now.date() + timedelta(days=1):", "if False:"),
    ("two values for one day are accepted", FRED, "if obs.period in seen:", "if False:"),
    ("a non-finite value is accepted", FRED, "if value is None or not is_finite(value):", "if value is None:"),
    ("dropped values are not counted", FRED, "                skipped += 1            # FRED writes", "                value = 0.0 if skipped >= 0 else value  # FRED writes"),
    ("observations are newest first", FRED, "for p, v in sorted(seen.items()))", "for p, v in sorted(seen.items(), reverse=True))"),
    ("the key stays in error text", FRED, "return redact(text, self._key)", "return text"),
    ("a network failure does not stop the rest", FRED, "            if transport_failed:\n", "            if False:\n"),
    ("only one observation is requested", FRED, '"sort_order": "desc", "limit": spec.history', '"sort_order": "desc", "limit": 1'),
    ("a key of any length is accepted", FRED, 'KEY_RE = re.compile(r"^[a-z0-9]{32}$")', 'KEY_RE = re.compile(r"^[a-z0-9]{8,}$")'),
    ("an oversized reply is read", FRED, "        if len(body) > MAX_BODY:\n", "        if False:\n"),
    ("an error code inside a 200 reply is ignored", FRED, 'if "error_code" in parsed:', "if False:"),
    ("an empty reply is an empty success", FRED, "        if not observations:\n", "        if False:\n"),
    ("a value one day past its age limit is fresh", BASE, "if age_days > spec.max_age_days:", "if age_days > spec.max_age_days + 1:"),
    ("a value exactly at its age limit is stale", BASE, "if age_days > spec.max_age_days:", "if age_days >= spec.max_age_days:"),
    # ---------------------------------------------------------------- service
    ("a failed fetch waits the long interval", SVC, "wait = self.refresh_seconds if snap.any_data else min(self.refresh_seconds, self.retry_seconds)", "wait = self.refresh_seconds"),
    ("data is served past its interval", SVC, "return now - snap.attempted_at >= timedelta(seconds=wait)", "return now - snap.attempted_at > timedelta(seconds=wait * 2)"),
    ("a refresh exactly at the interval waits", SVC, "return now - snap.attempted_at >= timedelta(seconds=wait)", "return now - snap.attempted_at > timedelta(seconds=wait)"),
    ("two callers fetch twice", SVC, "if not self._due(snap, now):       # another caller refreshed while this one waited", "if False:"),
    ("the provider event fires on every fetch", SVC, "if before is snap.any_data:", "if False:"),
    ("a first restricted state is not announced", SVC, "or (before is None and result.state == RESTRICTED):", ":"),
    ("a first unknown state is announced", SVC, "or (before is None and result.state == RESTRICTED):", "or (before is None):"),
    ("the provider failure text is shown", SVC, '"the provider failed unexpectedly (%s)" % type(exc).__name__', '"the provider failed unexpectedly (%s)" % exc'),
    # ---------------------------------------------------------------- API
    ("the change is upside down", API, "round(latest.value - previous.value, 6)", "round(previous.value - latest.value, 6)"),
    ("the history is the oldest values", API, "for o in obs[-HISTORY_SHOWN:]]", "for o in obs[:HISTORY_SHOWN]]"),
    ("a surprise below the forecast reads as above", API, 'surprise = "above" if event.actual > event.forecast else "below" if event.actual < event.forecast',
     'surprise = "above" if event.actual < event.forecast else "below" if event.actual > event.forecast'),
    ("the calendar window is ignored", API, "if lo <= e.release_time <= hi]", "if True]"),
    ("everything counts as released", API, '"released": event.release_time <= now,', '"released": True,'),
    # ---------------------------------------------------------------- settings and wiring
    ("a key without the provider is ignored", CFG, "        elif self.fred_api_key:\n", "        elif False:\n"),
    ("a malformed key is accepted", CFG, "if not KEY_RE.match(self.fred_api_key):", "if False:"),
    ("fred without a key is accepted", CFG, "            if not self.fred_api_key:\n", "            if False:\n"),
    ("the refresh interval can be a day", CFG, "if not 60 <= self.macro_refresh_seconds <= 3600:", "if not 60 <= self.macro_refresh_seconds <= 86400:"),
    ("a bad news impact is accepted", CFG, 'any(i not in ("high", "medium", "low") for i in self.news_impacts)', "False"),
    ("GT_NEWS_IMPACTS is ignored", CFG, "if raw_impacts else d.news_impacts,", "if False else d.news_impacts,"),
    ("GT_FRED_API_KEY is ignored", CFG, 'fred_api_key=(env.get("GT_FRED_API_KEY") or "").strip() or None,', "fred_api_key=None,"),
    ("the key shows in a printout of the settings", CFG, "fred_api_key: Optional[str] = field(default=None, repr=False)", "fred_api_key: Optional[str] = None"),
    ("fred is never used", CORE, 'FredProvider(settings.fred_api_key) if settings.macro_provider == "fred" else NoSeriesProvider()', "NoSeriesProvider()"),
    ("the news window sides are swapped", CORE, "RestrictionConfig(settings.news_before_minutes, settings.news_after_minutes,", "RestrictionConfig(settings.news_after_minutes, settings.news_before_minutes,"),
    ("the health entry reports macro as always fine", "goldterm/api/health.py", '"macro": macro,', '"macro": {"status": "ok", "detail": None},'),
]

# files added to the code that must be refused by the architecture tests: (name, path under goldterm, source)
INTRUDERS = [
    ("macro reads the database", "macro/intruder.py", "from ..db import session\n"),
    ("macro reads the safety kernel", "macro/intruder.py", "from ..safety import kernel\n"),
    ("macro reaches the order side", "macro/intruder.py", "from ..execution import service\n"),
    ("macro reads prices", "macro/intruder.py", "from ..marketdata import service\n"),
    ("macro reads the settings", "macro/intruder.py", "from ..config import Settings\n"),
    ("macro reads the wall clock", "macro/bias_clock.py", "from datetime import datetime\nNOW = datetime.now()\n"),
    ("macro writes a file", "macro/intruder.py", 'open("macro-cache.json", "w").write("{}")\n'),
    ("macro writes with pathlib", "macro/intruder.py", 'from pathlib import Path\nPath("macro-cache.json").write_text("{}")\n'),
    ("macro imports a third-party package", "macro/intruder.py", "import requests\n"),
    ("a pure macro module does network work", "macro/types_net.py", "import socket\n"),
    ("the agent reads macro data", "agent/intruder.py", "from ..macro import bias\n"),
    ("analysis reads macro data", "analysis/intruder.py", "from ..macro import bias\n"),
    ("market data reads macro data", "marketdata/intruder.py", "from ..macro import bias\n"),
]


def fresh():
    if SCR.exists():
        shutil.rmtree(SCR)
    (SCR / "terminal").mkdir(parents=True)
    shutil.copytree(REPO / "terminal" / "backend", SCR / "terminal" / "backend",
                    ignore=shutil.ignore_patterns("__pycache__", "*.db*", ".pytest_cache"))


def run_suite():
    try:
        p = subprocess.run([sys.executable, "-B", "-m", "pytest", "-x", "-q", "--tb=no", "-p", "no:cacheprovider"] + TESTS,
                           cwd=SCR / "terminal" / "backend", capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:  # a hang is a failure too, but it means a test should fail fast instead
        return 1, "TIMED OUT: a test hung with this breakage; make it fail fast"
    return p.returncode, (p.stdout.strip().splitlines() or [""])[-1]


def main(argv):
    dry = "--dry" in argv
    words = [a for a in argv if not a.startswith("--")]  # keywords, not flags
    chosen = [m for m in MUTATIONS if not words or any(w in m[0] for w in words)]
    extras = [i for i in INTRUDERS if not words or any(w in i[0] for w in words)]
    shard = next((a for a in argv if a.startswith("--shard=")), None)
    if shard:  # --shard=I/N runs every Nth mutation, so several shards can run side by side
        index, count = (int(part) for part in shard.split("=", 1)[1].split("/"))
        chosen = chosen[index::count]
        extras = extras[index::count]
    survivors, total = [], 0
    for name, rel, old, new in chosen:
        total += 1
        fresh()
        path = SCR / "terminal" / "backend" / rel
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            print("BAD MUTATION (matches %d times): %s" % (text.count(old), name))
            survivors.append(name + " [bad mutation]")
            continue
        if dry:
            print("matches   %s" % name)
            continue
        path.write_text(text.replace(old, new), encoding="utf-8")
        code, tail = run_suite()
        caught = code != 0
        print("%-9s %s   (%s)" % ("caught" if caught else "SURVIVED", name, tail), flush=True)
        if not caught:
            survivors.append(name)
    if not dry:
        for name, rel, source in extras:
            total += 1
            fresh()
            target = SCR / "terminal" / "backend" / "goldterm" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if not (target.parent / "__init__.py").exists():
                (target.parent / "__init__.py").write_text("", encoding="utf-8")
            target.write_text(source, encoding="utf-8")
            code, tail = run_suite()
            print("%-9s %s   (%s)" % ("caught" if code != 0 else "SURVIVED", name, tail), flush=True)
            if code == 0:
                survivors.append(name)
    if SCR.exists():
        shutil.rmtree(SCR)
    print("\n%d mutations, %d survived: %s" % (total, len(survivors), survivors or "none"))
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
