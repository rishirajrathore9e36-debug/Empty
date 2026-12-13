# 05. Implementation roadmap

Twelve stages, in the order requested. A stage is **done** only when its backend works
against real inputs, its unit and integration tests pass, the documentation is updated and
the result is reported. A stage that exists only as a user interface is not done.

Status as of 2026-12-13:

| stage | scope | status |
| --- | --- | --- |
| 1 | Repository audit and architecture | **done** (documents 01 to 05) |
| 2 | Backend foundation and database | **done** (see `terminal/README.md` for what is verified) |
| 3 | MT5 bridge and real market data | **built and tested; partly proven on your real demo account** (connection, fresh ticks and the broker clock seen working; candles from the real terminal and a real disconnect not yet seen) |
| 4 | Real-time dashboard | **built and tested; not yet opened by you on your real setup** (six live pages with the Stage 5 Analysis page and the Stage 6 Macro page, eight honest placeholders; a one-command launcher for the Windows laptop and the Mac is in `terminal/SETUP.md`) |
| 5 | Technical analysis and market structure | **built and tested; not yet run on real candles from your terminal** (formulas written down and checked by hand; drawn on the dashboard's chart and shown on its Analysis page, both checked only against the test double and synthetic candles) |
| 6 | Macro intelligence | **built and tested; the FRED adapter has never run against the real service, and no real calendar file has been read** (rates, dollar, Fed policy and VIX from FRED with your own free key; a calendar CSV you supply; a rule-based bias; a news restriction that says `unknown` rather than `clear` when it cannot tell; shown on the Macro page. Details: `docs/macro.md`) |
| 7 | Claude agent integration | not started |
| 8 | Strategy engine | not started |
| 9 | Independent risk management | not started |
| 10 | Paper execution | not started |
| 11 | Backtesting and journal | not started |
| 12 | Live broker execution with explicit approval | not started |

## Stage details

### Stage 1. Repository audit and architecture (done)
Documents 01 to 05; baseline of 315 passing tests; probes recorded in document 01.

### Stage 2. Backend foundation and database (done)
FastAPI application factory; settings from environment with safe defaults; SQLAlchemy models
(events, system state); persisted and ordered event store; in-process event bus; WebSocket
activity stream; safety kernel (modes, kill switch, live arming, order guard); pinned legacy
adapter and oracles; health endpoint that reports unconfigured parts honestly; layering test.
Exit criteria: tests pass; restart keeps the kill switch; no fabricated data anywhere.

### Stage 3. MT5 bridge and real market data (built; partly proven on real hardware)
Built: a read-only, signed, single-file Windows bridge (`mt5-bridge/gt_bridge.py`); the backend
client that refuses any unsigned or forged reply; measurement of the broker's server-time offset
from live ticks (confirmed by three distinct ticks, persisted, change detected); tick freshness
(fresh, delayed, stale, clock_error); symbol specification and account snapshot; completed
candles for M1 to D1 stored in UTC with the offset used and an observed or assumed flag; a
background poller with back-off; events on real transitions; health that reports connection and
freshness truthfully. Details: `docs/04` sections 5.6, 8 and 11.
Deferred on purpose: signed trade endpoints, the bridge's own hard limits and halt file, TLS
(all Stage 12); deal history (`/v1/history`, its time semantics are unverified); tick-by-tick
storage (Stage 11 decides what the backtester needs).
Exit criteria: against a real MT5 **demo** account, real XAUUSD bid, ask and candles appear in
the database with correct timestamps; unplugging the network flips the state to disconnected
within the configured time. Tests use a clearly named test double for MT5 in test code only;
production configuration has no mock mode.
Status: the second half is verified end to end with real processes and sockets against the test
double (`scripts/smoke_market.py`). The first half was run on your hardware on 2026-12-03 and
shows this: `gt_bridge.py --check` passed against the real terminal (a demo account on
`VTMarkets-Demo`, the `XAUUSD-VIP` specification, a real tick, three real M1 bars). The bridge on
the laptop and the backend on the Mac then reported `connected`, returned a fresh real tick (about
half a second old, spread 0.27) and measured the broker clock as +7200 s from live ticks, and
`/api/health` listed only "execution: not built yet (Stage 10)" as a blocker.
**Not yet seen on real hardware:** candles stored from the real terminal with correct timestamps,
unplugging the network, a market close, a daylight-saving change. These are what remains of the
exit criteria.

### Stage 4. Real-time dashboard (built; not yet opened by you on your real setup)
Built in `terminal/frontend` (Vite, React 19, TypeScript 5.9, Tailwind 4, Lightweight Charts 5):
fourteen pages in the navigation. **Five were wired to real endpoints in Stages 4 and 5 (Stage 6 adds a sixth, Macro):** Overview; Live market
(candlestick chart, price, broker clock, symbol, history fetch; since Stage 5 also six kinds of analysis
mark you tick); Analysis (Stage 5: bias per timeframe, indicators, structure); System logs (filters, pause,
expand, live from the WebSocket); Settings (admin token, mode, kill switch release, connections).
**The other nine** (AI agent, Signals, Open positions, Macro, Strategy lab, Backtesting, Risk,
Journal, Analytics) said "Not available", named the stage that builds them, asked the backend for
nothing and showed no sample data. Stage 6 made Macro live, so eight remain placeholders.
The WebSocket client reconnects with `since=<last sequence number>`, so a gap is repaired from the
stored log; it ignores repeats, treats a silent link as dead and handles a reset of the stream's
position. Request bodies are typed from the backend's OpenAPI document (`npm run gen:api`;
`scripts/export_openapi.py --check` fails when the saved copy is stale). Every reply is parsed at
runtime: a reply of the wrong shape is an error that is shown, never a default value. The backend
serves the built dashboard when `GT_FRONTEND_DIR` is set (`docs/04` section 12).
Rules the code and tests hold to:
* the dashboard cannot select, request or arm a live mode: the two live modes are shown disabled,
  and the source contains no call to the arming endpoints (a test fails if one appears);
* engaging the kill switch is one click and needs no token. Releasing it, changing the mode and
  fetching history need the admin token, which is kept in the page's memory only and is sent only
  as a header;
* nothing is drawn that the backend did not send. With no live tick the page says "No live price"
  and shows the last known tick labelled as such; a stale price is faded and labelled with its age;
  the chart shows closed candles only, in the viewer's time zone, and candles whose clock offset
  was assumed are drawn hollow;
* state is re-read at once when a `safety.*` or `marketdata.*` event arrives, without waiting for
  the next poll.
Exit criteria: live candles and activity stream render from the running backend; `npm test` and
type-check pass; pages with no backend say "not available". Met against the test double behind
the real bridge: 273 tests (after Stage 5), type-check, production build, 36 deliberate breakages caught, and a
52-check run in a real headless browser against the real backend. **Not met until you open it on
your real setup.**
Not built, on purpose or for later: a `Host` header allowlist (DNS rebinding, see the README),
security headers, checks of small screens and of browsers
other than headless Chromium, and any dashboard-side way to arm live trading (Stage 12 decides).

### Stage 5. Technical analysis and market structure (built; not yet run on real candles from your terminal)
Built as `goldterm.analysis`: arithmetic on bars it is handed. It has no import path to the database,
the feed, the clock, the settings, the web layer, the safety kernel, the risk engine, the execution
side or the AI side, and tests read its source to prove it. Formulas, conventions and parameters are
written in `docs/indicators.md`.
* **Indicators:** EMA 9, 20, 50, 100 and 200; RSI (Wilder); MACD; ATR (Wilder, plus the simple-mean
  ATR the legacy scripts use, kept apart); Bollinger Bands; Stochastic; ADX with +DI and -DI; VWAP
  (tick-volume weighted, restarted each UTC day, only on timeframes of one hour or less). A value
  that needs more bars than exist is `null`, never a default.
* **Structure:** swing highs and lows, break of structure, change of character, fair value gaps,
  order blocks, liquidity sweeps, equal highs and lows, premium and discount of the current range,
  previous day and week levels, swing pattern and structure state, breakouts and failed breakouts,
  and a volatility regime (ATR against its own average).
* **Multi-timeframe report:** D1, H4, H1, M15 and M5 with weights from `GT_MTF_WEIGHTS`. Each
  timeframe gets one vote per family (trend, momentum, structure), so indicators that move together
  are never counted as separate confirmations. Conflicts between timeframes are listed. A setup is an
  M15 liquidity sweep confirmed by an M5 structure break. The summary sentence is chosen from fixed
  templates, so it can only say what the numbers say.
* **API, read only, no token:** `GET /api/analysis/{timeframe}?limit=`, `GET /api/analysis/mtf?limit=` and
  `GET /api/analysis/{timeframe}/overlay?limit=` (the numbers the chart draws). Missing candles give `insufficient_data`. Stored candles that fail validation give a 503
  `invalid_candles` and are not repaired.

Exit criteria, met: every formula has a test against values worked out by hand (ADX, VWAP and the
swing rules against exact fractions or small series written out in the test); RSI agrees with the
legacy oracle, with one difference documented and pinned (a window with no price movement is `null`
here, where the legacy script reports 100); **look-ahead poison test** (garbage written over every
bar after *t* leaves every output at *t* unchanged), a prefix test, and deliberately leaky versions
of the code that these tests catch.
Also done: `scripts/mutation_check_analysis.py` damages one formula or rule at a time in a scratch
copy (a wrong smoothing constant, a close read where a wick is needed, a value taken from a later
bar, a moved boundary). All 286 damaged copies, including 7 files that read the clock, use random
numbers, open files or import the database, safety, risk or order code, were caught.
**Dashboard side, done:** the Live market chart draws EMAs, swings, BOS and CHoCH, sweeps and equal levels, the dealing range and the previous day and
week levels when the person ticks them (nothing by default); the Analysis page shows the multi-timeframe report and one timeframe's indicators and
structure. Both refuse a reply of an unexpected shape, show the backend's warnings, and say when the previous day levels come from an old daily candle.
Tested in jsdom, with a stand-in for the chart, and in a real headless Chromium that counts the canvas pixels each kind of mark adds (on synthetic candles,
labelled as such). **Not done:** a run on real candles from your terminal (so no comparison with your own chart yet), and your look at the chart marks on your own
screen.
The structure rules are mechanical conventions, written down so they can be checked. They report
what prices did. They do not say why and they do not predict.

### Stage 6. Macro intelligence (built; not yet run against the real FRED)
Built: `goldterm.macro` (standard library only) with typed observations, an explicit `unavailable` state
and a reason for every gap; a FRED adapter for twelve series (2-year, 10-year and real 10-year yields,
the broad dollar index, VIX, the Fed's target rate, CPI, core CPI, PPI, payrolls, unemployment, GDP); a
calendar reader for a CSV you supply (release time with a zone, impact, actual, forecast, previous; a bad
row is rejected with its line number, never repaired); a rule-based bias with one vote per family (rates,
dollar, policy, data surprises) that lists the data behind every vote and says `insufficient_data` when
fewer than two families can vote; a news restriction that is `restricted`, `clear` or `unknown` and fails
closed; four read-only endpoints; settings; events on real changes; and the dashboard's Macro page.
**FRED's terms shaped it:** no FRED content is stored (one in-memory snapshot per refresh interval, then
"unavailable" if a fetch fails), the FRED notice is shown, each user has their own key, and the agent
package may not import the macro package (FRED forbids using its API for AI or machine learning
systems). Details and the decision this leaves for Stage 7: `docs/macro.md`.
Not provided, and shown as such: the ICE DXY (FRED does not carry it), geopolitics, gold news and
central-bank demand: no provider for them is configured and nothing is written in their place.
Exit criteria: with a provider disabled the page says unavailable and no value is generated. Met in
tests and in the real-browser run (63 checks). **Not met yet:** a real FRED reply, and a real calendar.
Needs from you: your own free FRED key and a calendar file (`docs/macro.md`, "Checking that it works on
your setup").

### Stage 7. Claude agent integration
Tool layer (read-only and propose-only tools); the 14-step workflow as a state machine in code;
Claude is called for judgement and explanation, with schema-validated output; levels must come
from strategy candidates; proposals carry typed evidence (measured, calculated, hypothesis); the
agent can and does reject; every tool call is journaled; chat endpoint for natural-language
commands.
Needs from you: an Anthropic API key and the model to use.
Exit criteria: schema violations are rejected; a proposal with an invented level fails validation;
there is no tool that submits an order.

### Stage 8. Strategy engine
Ten strategies as independent plugins with identifier, conditions, stop and target logic,
minimum reward:risk, timeframes, required indicators and configuration; comparison view; one
vote per indicator family.

### Stage 9. Independent risk management
All required limits and profiles; sizing in lots from the broker's contract data; commissions and
spread inside the risk; decisions bound to a hash of every input; audit record for every
rejection; no martingale or risk escalation by construction.
Exit criteria: property tests (no approved order ever exceeds a limit); the agent package cannot
import the risk package's approving path (layering test).

### Stage 10. Paper execution
Execution service with idempotent ledger, paper venue with realistic spread and slippage,
manual-approval flow, reconciliation, position management, restart recovery.
Exit criteria: kill the process mid-order and restart: the ledger and positions reconcile with no
duplicate orders.

### Stage 11. Backtesting and journal
Event-driven replay with costs; walk-forward; out-of-sample; resampling of trades; metrics (net
profit, win rate, profit factor, expectancy, drawdown, average win and loss, Sharpe, Sortino,
recovery factor); journal and analytics pages.
Exit criteria: poison test passes for every strategy; resampler matches the legacy simulator on
a shared pool and seed.

### Stage 12. Live broker execution with explicit approval
Live arming exercised end to end on a **demo** account first, then a real account only on your
explicit instruction; bridge hard limits verified; kill switch drilled.
Exit criteria: a written drill checklist signed off by you.

## Needed from you

| decision or input | needed by | why |
| --- | --- | --- |
| ~~A Windows machine that can run MT5, and a VT Markets demo account~~ | Stage 3 | **done**: Windows 11 HP laptop, `VTMarkets-Demo`, Python 3.14 and the MetaTrader5 package work |
| ~~The exact gold symbol name and the server time zone~~ | Stage 3 | **done**: `XAUUSD-VIP`. The zone is measured by the system (about UTC+2 in winter); your `--check` output confirms it |
| ~~Run the bridge on the laptop and the backend on the Mac and send back the `--check` output and `/api/market/status`~~ | Stage 3 proof | **done** on 2026-12-03: connected, fresh ticks, broker clock measured |
| **Open the dashboard on the Mac** (the quickest way is `terminal/SETUP.md`: one launcher on each laptop) with the bridge running, look at Overview, Live market (tick the six boxes under "Analysis on the chart"), Analysis, System logs and Settings, press the kill switch once and release it in Settings, and tell me what is wrong, confusing or missing | Stage 4 proof | the only way to see the dashboard on your real data, your time zone and your screen |
| **Compare the analysis with your own chart** once the backend has stored real candles: open the dashboard's Analysis page (or `http://127.0.0.1:8000/api/analysis/H1` and `/api/analysis/mtf`), and tell me where a number, a level or a mark on the chart disagrees with what you see (RSI, EMA, a swing, the M15 sweep) | Stage 5 proof | the formulas are tested against hand-worked values, not against your terminal. Only you can say whether the definitions match how you read the chart |
| ~~Macro data providers and API keys~~ | Stage 6 | **decided and built**: FRED with **your own** free key (FRED's terms), and a calendar CSV you supply. No news provider yet |
| **Run the macro data on your setup:** make a free FRED key, run `python3 gold.py macro --fred` (typed hidden) and `python3 gold.py macro --calendar-file PATH`, restart the terminal, open the Macro page and tell me what each series says. Never send me the key | Stage 6 proof | the FRED adapter was tested only against replies written by hand from FRED's documentation |
| **Decide how macro results may reach the Claude agent**, given FRED's ban on use "in connection with developing or training AI or machine learning systems" | Stage 7 | the agent cannot import the macro package until you decide. Options will be put to you then |
| Anthropic API key and model | Stage 7 | the agent calls the Claude API |
| Your risk profile numbers (risk per trade, daily and weekly loss, drawdown, open positions) | Stage 9 | defaults will be conservative placeholders marked as such |
| Whether PostgreSQL in Docker is acceptable on your Mac | Stage 2 follow-up | SQLite is used until then |

## Risk register

| risk | mitigation |
| --- | --- |
| MT5 Python API cannot run on macOS | separate bridge on Windows; contract defined in document 04 |
| The MT5 Python API may not expose the broker's trading-session schedule | not exposed by the bridge so far. Tick freshness shows when the market is quiet; a configured schedule is planned |
| Broker server time differs from UTC and changes with daylight saving | built: the offset is measured, never assumed; history older than the first measurement is flagged `assumed`. Not yet seen across a real change: tested only with a simulated jump |
| Commission is not in symbol data | estimated from recent deals per lot, or configured |
| LLM output could contain invented numbers | schema validation and "levels must come from candidates" rule |
| Backtest overfitting | out-of-sample and walk-forward reporting; costs always on |
| A bug could place unwanted orders | paper default, live arming, bridge hard limits, kill switch, ledger idempotency |
| A web page you visit could reach the backend on `127.0.0.1` through DNS rebinding | the backend binds to loopback; everything that changes state, except engaging the kill switch, needs the admin token. A `Host` allowlist is planned and **not built** |
| Docker cannot be run in the build environment | compose files are provided and marked **not executed here** |
