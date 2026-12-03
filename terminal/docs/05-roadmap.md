# 05. Implementation roadmap

Twelve stages, in the order requested. A stage is **done** only when its backend works
against real inputs, its unit and integration tests pass, the documentation is updated and
the result is reported. A stage that exists only as a user interface is not done.

Status as of 2026-12-03:

| stage | scope | status |
| --- | --- | --- |
| 1 | Repository audit and architecture | **done** (documents 01 to 05) |
| 2 | Backend foundation and database | **done** (see `terminal/README.md` for what is verified) |
| 3 | MT5 bridge and real market data | **built and tested against a test double; real-terminal proof pending** (needs the run on your laptop) |
| 4 | Real-time dashboard | not started |
| 5 | Technical analysis and market structure | not started |
| 6 | Macro intelligence | not started |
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

### Stage 3. MT5 bridge and real market data (built; real-terminal proof pending)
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
double (`scripts/smoke_market.py`). The first half needs your laptop: `gt_bridge.py --check`,
then the bridge and the backend running together on your demo account.

### Stage 4. Real-time dashboard
React, TypeScript, Tailwind, Lightweight Charts; the thirteen pages wired to real endpoints;
WebSocket client with reconnect and gap repair from event sequence numbers; types generated
from the backend's OpenAPI document. Pages whose backend does not exist yet show "not
available", not sample data.
Exit criteria: live candles and activity stream render from the running backend; `npm test` and
type-check pass.

### Stage 5. Technical analysis and market structure
All listed indicators with formulas written down in `docs/indicators.md`; swing, BOS, CHoCH,
fair value gaps, order blocks, liquidity sweeps, equal highs and lows, premium and discount,
previous day and week levels; structure states and volatility regimes; multi-timeframe report
with configurable weights.
Exit criteria: every formula has a hand-computed test; RSI agrees with the legacy oracle;
**look-ahead poison test**: replacing all bars after bar *t* with garbage leaves every output at
*t* unchanged.

### Stage 6. Macro intelligence
Provider interface with typed observations (value, period, published time, fetched time, source,
URL) and an explicit `UNAVAILABLE` state; calendar with actual, forecast, previous, release time
and impact; yields, real yields, dollar index and volatility; rule-based bias with the data points
behind each factor; configurable high-impact event restrictions.
Needs from you: which data providers and API keys (decision list below).
Exit criteria: with a provider disabled the page says unavailable and no value is generated.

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
| **Run the bridge on the laptop and the backend on the Mac** (steps in `mt5-bridge/README.md`) and send back the `--check` output and `/api/market/status` | Stage 3 proof | the only way to verify the code against a real terminal |
| Macro data providers and API keys | Stage 6 | no provider is chosen yet; none will be invented |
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
| Docker cannot be run in the build environment | compose files are provided and marked **not executed here** |
