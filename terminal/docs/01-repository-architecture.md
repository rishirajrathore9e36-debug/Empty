# 01. Existing repository architecture

Audit of `jakeschincariol/day-trader-skill`, plugin version 2.0.0, commit
`3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd` (shallow clone), audited on 2026-11-30.
Licence: MIT, Copyright (c) 2026 Jake Schincariol.

Every claim carries a tag saying how it was checked:

- **[code]** read in the source (line numbers given where they help)
- **[run]** observed by executing the code, the tests or a shell command
- **[doc]** taken from a SKILL.md or the README and not re-checked in code

Section 9 states exactly how much of the repository was read line by line.

## 1. What the repository is

A Claude plugin made of eleven "skills". Each skill is one folder holding:

1. `SKILL.md`: instructions that Claude reads and follows (frontmatter `name`,
   `description`, `argument-hint`, then the method, rules and safety text).
2. One standard-library Python tool (`scan.py`, `news.py`, ...) that does the
   arithmetic and the data fetching. [code]
3. Where needed, an example config file.

Around them: `.claude-plugin/plugin.json` and `marketplace.json` (plugin 2.0.0,
`"skills": "./"`), a README, the MIT licence and a `tests/` folder with an offline
fixture set cut from real data. 85 tracked files: 24 `.py` (11 tools, 12 test
modules, 1 loader), 12 `.md`, 32 `.json`, plus `.txt`, `.xml`, `.csv`, `.gz`, `.zip`. [run]

## 2. Layout

```
day-trader-skill/
  .claude-plugin/        plugin.json, marketplace.json
  LICENSE                MIT
  README.md
  trader-scanner/        SKILL.md, scan.py
  trader-news/           SKILL.md, news.py
  trader-entry/          SKILL.md, entry.py
  trader-exit/           SKILL.md, exit.py
  trader-timemachine/    SKILL.md, timemachine.py
  trader-risk/           SKILL.md, check.py
  trader-budget/         SKILL.md, size.py, config.example.json, targets.example.json
  trader-broker/         SKILL.md, ticket.py, claude_desktop_config.example.json
  trader-alerts/         SKILL.md, alerts.py, alerts.example.json
  trader-analyst/        SKILL.md, facts.py, metrics.example.json
  trader-pelosi/         SKILL.md, ptr.py
  tests/                 12 test modules, _load.py, fixtures/
```

Tool sizes in lines: scan 1,083, news 546, entry 960, exit 735, timemachine 956,
check 819, size 881, ticket 720, alerts 787, facts 548, ptr 566. [run]

## 3. The three layers

| layer | what it is | who runs it |
| --- | --- | --- |
| Instructions | the SKILL.md files | Claude reads them and follows them |
| Tools | eleven short-lived Python CLIs | Claude runs them in a shell |
| State | JSON files in a `trader/` folder in the user's working directory | the tools read and write them |

There is no code layer between the tools. No script imports or executes another
one: a search for `importlib`, `sys.path`, `subprocess`, `os.system`, `runpy`,
`__import__` and `exec(` across `trader-*/*.py` finds one hit, `subprocess.run`
for the optional `pdftotext` binary in `ptr.py:342`. [run]
**Claude is the orchestrator**: it decides which tool runs next, passes results
between them by file, and applies the rules in the SKILL.md files.

## 4. The file interface (the `trader/` folder)

| file | written by | read by |
| --- | --- | --- |
| `trader/universe.txt` | scanner `universe` | scanner `daily`, `orb` |
| `trader/watchlist.json` | scanner `daily`, `orb` (`mode`, `as_of`, `universe`, `scanned`, `failed`, `hits[]`) | news, entry `watchlist` |
| `trader/config.json` | the user (start from `trader-budget/config.example.json`) | scanner, entry, exit, budget, risk, broker, news, analyst |
| `trader/entry.json` | entry (`check --write`, or `watch` on trigger) | exit |
| `trader/plan.json` | exit `plan --write` | timemachine, budget, alerts `--from-plan`, news, broker `flatten` |
| `trader/timemachine.json` | timemachine `--write` | timemachine `chart --from` |
| `trader/orders.json` | budget `--write`; broker `flatten` (replaces it) | risk, broker |
| `trader/prices.json` | alerts `quote --write` | budget, risk |
| `trader/portfolio.json` | broker (`fill`, `result --filled-qty`) | risk, budget, news, pelosi, alerts |
| `trader/state/risk.json` | risk (one verdict per order, with a fingerprint) | broker |
| `trader/state/broker.json` | broker (every yes, no, placed, failed, filled, with max loss) | risk |
| `trader/alerts.json`, `trader/state/alerts.json` | alerts | alerts |
| `trader/state/news.json` | news (seen items, kept 30 days) | news |
| `trader/state/pelosi.json`, `ptr-pdfs/` | pelosi | pelosi |
| `trader/metrics.json` | analyst `--metrics` | the user |

Sources: [doc] for the table as a whole; the risk, broker and budget rows were
confirmed in `check.py`, `ticket.py` and `size.py`. [code]

File writes are atomic (write to `*.tmp`, then `os.replace`). [code: check.py:806-810, ticket.py:127-135]

## 5. The one-trade chain

```
scanner -> news -> entry -> exit -> timemachine -> budget -> risk -> broker     one trade
alerts: stop, target, flat by the close                                          while it is open
news / analyst / pelosi                                                          on a schedule
```

Each arrow is a file. `entry.py watch` is the only long-running mode (it wakes
after each bar closes); everything else is a one-shot command. [doc]

## 6. Execution and permissions

**Network.** Eight of the eleven tools import `urllib.request`: alerts, analyst,
entry, exit, news, pelosi, scanner, timemachine. Three have no network code at
all: `check.py` (risk), `size.py` (budget), `ticket.py` (broker). [run]

Hosts referenced in the code: `query1`/`query2`/`feeds.finance.yahoo.com`
(Yahoo Finance charts, spark and headline RSS), `www.nasdaqtrader.com` (symbol
directories), `www.sec.gov` and `data.sec.gov` (EDGAR), `disclosures-clerk.house.gov`
(House filings), `stooq.com` (backup quotes). [run]

**No tool can place an order.** A search for broker endpoints and POST calls
finds none. [run] Orders are placed by Claude calling a separately installed
Alpaca MCP server (or Interactive Brokers' connector). [doc]

**The approval gate.** The README promises "no trade goes through until you say
yes". The mechanism has three parts [doc], and this is where each one lives:

| gate | where it is enforced |
| --- | --- |
| 1. `trader-risk` passed this exact order today | `ticket.py status_of()` matches the order's fingerprint against `state/risk.json` and labels it READY or not. [code: ticket.py:326-340] |
| 2. the user typed an explicit yes for this one order | `ticket.py parse_yes()` (see 6.1). [code: ticket.py:271-297] |
| 3. the user clicked Allow once on Claude's own card | a client-side permission setting ("Needs approval"). [doc] |

`ticket.py` never talks to a broker. [run] So gates 1 and 2 are checked by
Claude running `ticket.py` and obeying SKILL.md, and gate 3 is a setting in the
Claude app. **At code level the gate is advisory: nothing in the repository
stops a direct call to a broker tool.** That is acceptable for a human-in-the-loop
chat workflow and is not acceptable for an automated terminal. The new system
enforces the equivalent rules in a server process that holds the broker access.

### 6.1 What counts as "yes"

`parse_yes(reply, order, batch_symbols)` accepts a reply only if it starts with
`yes` or `y`, is not a question, contains none of the batch words (`all`, `every`,
`both`, `each`, ...), none of the doubt words (`no`, `not`, `wait`, `but`, `if`,
`maybe`, ...), names no other symbol from the batch, and any number it contains
matches a number on the order. [code: ticket.py:52-55, 271-297]

Observed: `yes`, `y` and `Yes, buy 8 TSLA` pass. `yes to all`, `sure`, `ok`,
`yes but wait`, `yes 9 shares`, `yes?` and `yes NVDA` are rejected, each with a
plain reason. [run]

### 6.2 The fingerprint

`fingerprint(order)` is the first 16 hex characters of SHA-256 over the canonical
JSON of the order's Alpaca fields (`symbol`, `side`, `qty`, `type`,
`time_in_force`, prices, `order_class`, bracket legs, ...). The tuple of fields
and the function are byte-identical in `check.py` and `ticket.py`. [run]

Limit found: the `plan{}` object and the `why` text are **not** hashed, so a PASS
survives a change to `plan.entry`, even though the risk check measured the risk
from it. [run] The new risk engine binds each decision to a hash of every input
it used.

## 7. Dependencies and runtime

- Python 3.8+, standard library only. A test forbids `zoneinfo`, `str.removeprefix`
  and `list[...]` style generics in the tools. [code: tests/test_repo.py:103-119]
- One optional external binary: `pdftotext` (poppler) for the Pelosi tool. [code: ptr.py:337-343]
- New York time is hand-written: the DST rule lives in a copy of `eastern_offset`
  in **nine** scripts, and the NYSE holiday and early-close tables (2026 and 2027
  only) are copied into **five** (alerts, entry, exit, risk, scanner). [run]
- Polite networking: pauses of 0.3 to 0.5 s between requests, a descriptive
  `User-Agent`, one retry on HTTP 429 then a fallback host. [code: constants; doc]
- Paper trading is the default: `"paper": True` in the defaults of `check.py`
  and `size.py`. [code]

## 8. The test suite

315 tests in 12 modules. All pass on Python 3.13 in 10.5 seconds. [run]

| module | tests | module | tests |
| --- | --- | --- | --- |
| test_timemachine | 47 | test_exit | 14 |
| test_risk | 43 | test_analyst | 13 |
| test_entry | 39 | test_repo | 11 |
| test_scanner | 36 | test_broker | 18 |
| test_budget | 31 | test_pelosi | 16 |
| test_alerts | 30 | test_news | 17 |

Tests run offline against fixtures cut from real data (TSLA's 5-minute bars for
the 60 days to 2026-10-19, the 10:15 opening-range scan, Yahoo headlines, the House
Clerk index, real PTR text, real XBRL facts). Scripts are loaded by file path with
`importlib` because the folder names contain hyphens (`tests/_load.py`). [code]

Three repository-shape tests constrain how the project may be extended:

1. `test_root_matches_the_reel` pins the exact set of root entries. A new top-level
   folder needs a deliberate edit to this test.
2. `test_no_em_dashes_and_no_personal_email` rejects the em dash character in
   every text file outside `tests/fixtures`. New docs and code must avoid it.
3. `test_every_tool_runs_on_python_3_8` scans only the `trader-*` folders, so the
   new backend is free to use a modern Python.

## 9. Findings that shape the design

| # | finding | consequence |
| --- | --- | --- |
| F1 | Eleven independent tools, coordinated by Claude through files. No sibling imports. [run] | They can be called programmatically (import by path) without changing them. |
| F2 | Everything is US-equity-shaped: NYSE 9:30 to 16:00 sessions, holiday tables for two years, long-only, whole shares, cents, USD, Yahoo data, Alpaca order schema, ticker regex of at most five letters. [code] | The Gold workflow cannot reuse the gating, sizing or session code unchanged. |
| F3 | The approval gate is enforced by prompts and a client setting, not by code. [code, run] | The terminal needs a server-side execution service that is the only holder of broker access. |
| F4 | The risk check has per-trade dollar loss, daily risk, trades per day, minimum reward:risk, order count, window, blocked list, position and cash caps, duplicates and a day-trade guard. It has no weekly loss, drawdown, open-position cap, consecutive-loss limit, spread or slippage limit, news blackout, percent-of-equity risk, lot sizing or commission model. [code: check.py:70-77] | The independent Gold risk engine is mostly new work. The design patterns are worth keeping. |
| F5 | "Daily loss" adds the full max loss at the stop of every entry placed today, win or lose; it is risk committed, not realised P&L. [code: check.py:389-396, 615-621] | Keep the conservative idea, add realised and floating P&L from the broker. |
| F6 | The Time Machine is a single-plan bootstrap simulator with a fixed 78-bar session and an opening-range-only history replay. It is not a backtester. [code: timemachine.py:86, 451-490] | The backtesting engine is new. The simulator core is adaptable. |
| F7 | `exit.py` ATR is a simple mean of true ranges over 14 bars (first bar uses high minus low), not Wilder smoothing. `scan.py` RSI is Wilder. [code: exit.py:469-480, scan.py:485-495] | The new indicator engine implements Wilder ATR explicitly and documents the difference. |
| F8 | Fingerprint does not cover `plan{}`. [run] | Bind risk decisions to a hash of all inputs. |
| F9 | The legacy risk gate blocks a gold order three ways: fractional volume (`0.10` is "whole shares only"), the symbol (`XAUUSD` "does not look like a US stock or ETF ticker") and the clock (Sunday evening is "closed"). [run] | Confirms F2 empirically. |

The simulator reproduces the README's published TSLA numbers exactly (target
first 29.4 %, stop first 25.5 %, neither 45.1 %, history 33 fired, 13 target,
15 stop, 5 neither) and 10,000 replays take about one second. [run]

## 10. Coverage of this audit

Read line by line: the README, LICENSE, both plugin manifests, all eleven
`SKILL.md` files, the three example configs shown, `tests/_load.py`,
`tests/test_repo.py`, and `trader-risk/check.py` in full.

Read in the relevant functions only (the logic that matters for reuse):
`size.py` (defaults, `size_trade`, `bracket_order`), `ticket.py` (constants,
fingerprint, `parse_yes`, `status_of`, `apply_fill`), `timemachine.py` (sessions,
pool, `simulate`, `history_replay`, `time_machine`, verdict logic), `entry.py`
(`evaluate`), `exit.py` (`compute`, `parse_stop`, `parse_target`, `atr_of`),
`alerts.py` (`evaluate`), `scan.py` (`rsi`, `find_setups`, the opening-range
functions) and `news.py` (constants, `tag`, `dedupe`).

Inventoried structurally only (function index, imports, constants, SKILL.md):
the command-line plumbing and fetchers in every tool, `facts.py`, `ptr.py`, and
the test modules other than `test_repo.py` (test counts per file were taken, test
bodies were not read).

Rule for later stages: before any legacy module is adapted, it is read in full
and pinned by characterization tests first. The adapter layer also pins the
SHA-256 of every legacy file so that an unreviewed change is caught by a test.

Commands used: `python3 -m unittest discover -s tests`, `grep` for imports,
network use, hosts and constants, an `importlib` probe comparing fingerprints and
running `parse_yes` and the legacy gate on a synthetic gold order, and
`timemachine.py run --offline` on the bundled fixture.
