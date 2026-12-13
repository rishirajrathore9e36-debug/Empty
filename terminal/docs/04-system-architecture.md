# 04. System architecture

Items marked **(built)** exist in `terminal/backend` and have passing tests. Everything else is
design, labelled with the stage that builds it. Nothing here claims behaviour that has not been run.

## 1. Constraints that shape the design

1. Paper trading is the default. Live trading needs an explicit, expiring, server-side activation
   that a dashboard button cannot supply on its own.
2. The risk engine is a separate component. The Claude agent can propose. It cannot approve,
   it cannot submit, and it has no import path to the code that does.
3. Missing data is shown as missing. No price, indicator, macro value or account figure is
   estimated or invented. Live prices come from MT5, never from Yahoo.
4. The MT5 Python package is expected to run on Windows only (to be confirmed in Stage 3), so MT5
   sits behind a bridge on a Windows machine or VM.
5. Local first: one user, one backend, one Windows box on the LAN. Nothing is exposed to the internet.

## 2. Containers and services

| container | runs on | job | stage |
| --- | --- | --- | --- |
| `frontend` | browser on the Mac | fourteen-page dashboard (React, TypeScript, Tailwind, Lightweight Charts) | 4 (**built**: six live pages, including the Stage 5 Analysis page and the Stage 6 Macro page, and eight "Not available" placeholders; the backend serves it when `GT_FRONTEND_DIR` is set; section 12) |
| `backend` | Mac, native or Docker | modular monolith: API, WebSocket, analysis, agent, risk, execution | 2 (skeleton, safety kernel, events **built**), 3 (market data **built**), 5 (analysis **built**, section 13) |
| `postgres` | Docker | system of record | 2 (compose file written, **not run**) |
| `redis` | Docker | tick cache and fan-out between processes | 3 (declared, off by default) |
| `mt5-bridge` | Windows PC or VM on the LAN | the only process holding an MT5 session; narrow signed API; its own hard limits | 3 |
| MetaTrader 5 terminal | same Windows machine | VT Markets account session | 3 |
| Anthropic API | internet | Claude calls for the agent | 7 |
| macro providers | internet | FRED (economic series, your own key) and a calendar CSV you supply | 6 (built) |

The backend is one process on purpose. Modules talk through function calls and the event log, not
through a network, so a stage can be tested without standing up the others.

## 3. Directory structure

```
day-trader-skill/                 original repository (trader-* folders, tests/, LICENSE unchanged)
  NOTICE.md                       attribution and statement of changes
  terminal/
    README.md
    .env.example
    docker-compose.yml            written, not run
    docs/                         01 to 05 (this audit and plan), indicators.md (Stage 5 formulas)
    scripts/pin_legacy.py         records or checks SHA-256 pins of the audited legacy scripts
    scripts/mutation_check.py     breaks each safeguard in a scratch copy, expects the tests to fail
    scripts/mutation_check_analysis.py  does the same to the Stage 5 formulas and rules
    scripts/smoke_server.py       drives a real uvicorn process over HTTP and WebSocket
    scripts/smoke_market.py       real backend + real bridge process, MT5 test double behind it
    scripts/fake_mt5_bridge.py    TEST HARNESS: the real bridge on top of the MT5 test double
    scripts/smoke_dashboard.py    real backend + real bridge process + real headless Chromium
    scripts/mutation_check_frontend.py  breaks the dashboard in 58 ways, expects the tests to fail
    scripts/mutation_check_macro.py     breaks the Stage 6 macro rules and import limits, expects the tests to fail
    scripts/record_macro_fixtures.py    writes the dashboard's recorded macro replies from synthetic providers
    scripts/export_openapi.py     writes or checks the OpenAPI copy that the dashboard's types come from
    scripts/third_party_notices.py  writes the licence notices shipped with the dashboard
    backend/
      pyproject.toml
      Dockerfile                  written, not run
      goldterm/
        config.py                 settings from environment, safe defaults            (built)
        timeutil.py               UTC helpers                                         (built)
        core.py                   wires engine, bus, safety kernel                    (built)
        app.py                    FastAPI factory                                     (built)
        db/                       engine, models (events, system_state, candles)      (built)
        events/                   persisted event bus                                 (built)
        safety/                   modes, kill switch, live arming, order guard        (built)
        legacy/                   pinned loader, oracles over the old scripts         (built)
        api/                      health, events, safety, market, analysis, WebSocket (built)
        marketdata/               bridge client, server clock, freshness, candles     (built, stage 3)
        analysis/                 indicators, structure, regime, levels, multi-timeframe (built, stage 5)
        macro/                    FRED and calendar-file providers, bias, restrictions (built, stage 6)
        agent/                    tools, workflow, proposal schema                    stage 7
        strategies/               ten strategy plugins                                stage 8
        risk/                     independent risk engine, sizing                     stage 9
        execution/                ledger, paper venue, reconciliation                 stage 10
        backtest/                 replay, walk-forward, resampling                    stage 11
      tests/
    mt5-bridge/                   gt_bridge.py: read-only, single file                (built, stage 3)
    frontend/                     React application                                   (built, stage 4)
```

Import rules, enforced by `tests/test_layering.py` **(built)**:
`agent` may not import `execution`, `safety`, `risk`, `api`, `db`, `legacy`. `risk` may not import
`agent` or `execution`. `safety`, `events`, `db` and `legacy` sit at the bottom and may not import
anything above them (`safety` may use `db` and `events`). Nothing outside `legacy/loader.py` may use
`exec`, `eval`, `compile`, `__import__`, `importlib` or edit `sys.path`. `analysis` imports nothing from the
rest of the terminal and, besides its own modules, only `math`, `dataclasses`, `typing` and `__future__`: it cannot reach a
database, the clock, a file, the network, a setting or a random number. The agent may read analysis results;
analysis may not read the agent.

## 4. Data flow

```
 MT5 terminal (VT Markets)
        |  MetaTrader5 Python API (Windows)
        v
 +---------------+   signed requests, LAN    +-----------------------+
 |  mt5-bridge   | <-----------------------> | backend: marketdata   |
 | (hard limits) |                           | freshness, candles    |
 +---------------+                           +-----------+-----------+
                                                         | candles, ticks, symbol spec, account
                                                         v
                       +------------------+      +--------------+
                       | analysis (TA,SMC,| ---> | strategies   | --> candidates (entry, stop, target)
                       | multi-timeframe) |      +--------------+
                       +------------------+              |
 macro providers --> macro engine --------------------->  |
                                                         v
                                              +---------------------+
                                              |   Claude agent      |  read-only and propose-only tools
                                              |   (no order tool)   |  Anthropic API
                                              +----------+----------+
                                                         | proposal (decision = PROPOSED)
                                                         v
                                              +---------------------+
                                              |    risk engine      |  independent; rejects, cannot be overridden
                                              +----------+----------+
                                                         | approved intent + hash of every input
                                                         v
                                              +---------------------+
                                              |  execution service  |  mode gate, kill switch, idempotency, ledger
                                              +-----+-----------+---+
                                          paper     |           |  live (armed, demo account first)
                                                    v           v
                                            paper venue     mt5-bridge /trade
                                                     \         /
                                                      v       v
                                              reconciliation --> positions, journal
 every step publishes events --> event store --> /ws/activity --> dashboard
```

The agent receives results of analysis and risk validation through injected callables. It never
holds a reference to the execution service, the broker client or the safety kernel's mutators.

## 5. Execution architecture

### 5.1 Modes **(built)**

| mode | signals | orders | venue | human approval |
| --- | --- | --- | --- | --- |
| `analysis_only` | no | no | none | n/a |
| `signal_only` | yes | no | none | n/a |
| `paper` (default) | yes | yes | simulated | no |
| `manual_approval` | yes | yes | live | every order |
| `automated_live` | yes | yes | live | no |

`manual_approval` and `automated_live` are the live-capable modes.

### 5.2 Order guard **(built)**

`guard_order_submission(venue, account_kind, approval_id)` is the single question the execution
service must ask before any order leaves, evaluated at submission time. It collects every failing
reason, not just the first, so the audit record is complete.

| check | denies when |
| --- | --- |
| kill switch | engaged, or its state cannot be read |
| venue | not `paper` or `live` |
| mode | mode has no venue, or its venue differs from the requested one |
| server flag (live) | `GT_ALLOW_LIVE` is not true |
| armed (live) | no unexpired arming |
| account kind (live) | not `demo`, unless `GT_ALLOW_REAL_ACCOUNT` is true |
| approval (manual mode) | no approval accepted by the verifier. The default verifier accepts nothing; Stage 10 wires a persisted approval bound to the order hash |

Every denial is written to the event log as `safety.order_denied`.

### 5.3 Live activation **(built)**

```
operator             API (token required)                  server log            kernel state
select live mode --> POST /api/safety/mode                                       mode set only if GT_ALLOW_LIVE=true
request arming ----> POST /api/safety/live/request-arm ---> prints one-time code  challenge stored as a hash, short expiry
read the code on the server console, type it into the dashboard
confirm ------------> POST /api/safety/live/arm {code} -------------------------> armed_until = now + ttl, challenge deleted
```

Arming is cleared by: expiry, the kill switch, any mode change, any restart. Five wrong codes
destroy the challenge. The code is never in an HTTP response, an event or the database.
A dashboard click alone cannot arm: the token, the server flag, the mode and the console code are
four separate conditions.

### 5.4 Kill switch **(built)**

* Engaging needs no token (it can only reduce risk). Releasing needs the admin token.
* It is read from the database on every guard call, so it stops the next submission immediately.
* It disarms live trading. Releasing it does not re-arm and resets a live-capable mode to the default.
* Corrupt or unreadable state counts as engaged.
* Stage 3 adds forwarding to the bridge, which keeps its own halt flag.
* Decision recorded: while engaged the guard denies all submissions, including position-closing ones.
  Positions keep their broker-side stop and target. A separately authenticated "flatten" command is
  a Stage 10 design item and is listed as an open question for the owner.

### 5.5 Idempotency, ledger, reconciliation (stage 10)

* Every order intent has an `intent_id` and an `idempotency_key = sha256(canonical JSON of all inputs)`
  with a unique index. A retry returns the existing record instead of placing a second order.
* Ledger states: `created`, `risk_approved`, `submitted`, `acknowledged`, `partially_filled`,
  `filled`, `rejected`, `cancelled`, `expired`, `unknown`. A timeout moves to `unknown`, never to a guess.
* The broker is the source of truth for positions and the ledger for intent. After a crash or on a
  schedule, reconciliation matches broker orders to intents by a reference stored in the order's
  comment or magic field (field sizes to be confirmed in Stage 3). Mismatches publish events and
  block new orders until resolved.

### 5.6 MT5 bridge security (stage 3: read side built; trade side is stage 12)

Built and tested in Stage 3 (`terminal/mt5-bridge/gt_bridge.py`, protocol GTv1):

* **Read only.** The file contains no order code (a test searches it for the MetaTrader5 order,
  check and close functions), uses no MT5 login or password (it attaches to the terminal that is
  already logged in), and answers GET only. Any other method gets 405 without touching MT5.
* **Signed requests.** HMAC-SHA256 over `GTv1`, method, the exact path and query, a timestamp, a
  random nonce and the body hash, with a key of at least 32 characters from the environment.
  Skew limit 30 seconds, nonce cache for replay protection, constant-time comparison.
* **Signed replies.** The reply is signed over the request's nonce, a timestamp, the HTTP status and
  the body hash. The backend refuses any reply that is unsigned, signed with another key, or signed
  for another request. An unsigned 401 or 403 is reported as an authentication problem. Nothing
  from a refused reply is used.
* **Scope.** A required `--symbols` allow-list (a symbol outside it is refused before MT5 is
  asked), an optional source-address allow-list, and a refusal to listen on a non-loopback address
  without one. Positions and orders are filtered to the allowed symbols. The account login is
  masked and the account holder's name is never sent.
* **Honest data.** A value MT5 does not provide is `null`. NaN and infinity never leave the bridge.
  MT5 being down is a signed 503 `mt5_unavailable`, not an empty answer. The bridge re-initialises
  MT5 itself, at most every two seconds.
* **Single threaded**, because the MT5 Python API is not thread safe.

Known limits: the channel is signed but not encrypted (plain HTTP on the LAN), so prices and the
balance could be read by someone on the same network. Use a network you trust. TLS with a pinned
certificate is a later hardening step.

Planned for Stage 12, not built: separate trade key and trade endpoints, per-order and total lot
limits, an orders-per-minute limit, a halt file that blocks every trade endpoint, and a refusal of
real accounts unless enabled on the Windows side.

## 6. Data model

| table | purpose | stage |
| --- | --- | --- |
| `events` | append-only activity and audit log, one row per real event **(built)** | 2 |
| `system_state` | persisted mode, kill switch, arming state **(built)** | 2 |
| `candles` | completed candles, UTC time plus the broker's own timestamp, offset used and whether it was observed or assumed **(built)** | 3 |
| `symbols`, `account_snapshots` | stored symbol specifications and account history (today they are read live from the bridge and not stored) | later |
| `macro_observations`, `calendar_events` | **not built, on purpose:** FRED's terms forbid storing its content, so macro data is held in memory for one refresh interval and the calendar is read from your file | n/a |
| `agent_runs`, `tool_calls`, `proposals` | what the agent was asked, called and proposed | 7 |
| `risk_decisions` | every approval and rejection with its inputs and hash | 9 |
| `order_intents`, `orders`, `fills`, `positions` | execution ledger | 10 |
| `trades`, `journal_entries`, `backtest_runs` | outcomes and research | 11 |

`events` columns: `id` (monotonic sequence), `ts` (UTC), `source`, `type` (`domain.action`),
`level`, `message`, `data` (JSON). The ORM refuses updates and deletes of events. Raw SQL still
could, so production should also revoke those rights from the application database user.

## 7. Event model **(built)**

Only real events are published. Examples that exist today: `system.startup`, `system.shutdown`,
`safety.startup`, `safety.kill_switch.engaged`, `safety.kill_switch.released`, `safety.mode.changed`,
`safety.mode.denied`, `safety.live.arm_requested`, `safety.live.arm_denied`, `safety.live.armed`,
`safety.live.disarmed`, `safety.live.expired`, `safety.order_denied`, `api.auth.denied`.

State changes and their events are written in one database transaction, then subscribers are woken.
`/ws/activity?since=N` replays stored events after N and then follows live, reading from the
database each time it is woken, so a client that reconnects with its last sequence number sees no
gap and no duplicate. A heartbeat message every few seconds lets the client detect a dead link.
The server checks the `Origin` header of WebSocket connections against an allowlist.

## 8. Time

Every timestamp the backend stores or serves is UTC. MT5's Python API returns tick and candle
times as the **broker's server time written as if it were UTC**. For a server on UTC+2 every raw
time is two hours ahead of the truth, so nothing from MT5 may be used without correction.

Nothing in the API says what the offset is, so Stage 3 **measures** it (`marketdata/servertime.py`):

1. For each new tick, `tick time - the bridge computer's UTC clock` equals the offset minus the
   tick's age. The value is snapped to the nearest half hour, and discarded (not rounded) when it is
   not within two minutes of one.
2. An offset is adopted only after three **distinct** ticks in a row agree. The same tick repeated
   (market closed) never counts. One odd sample changes nothing. A different offset needs the same
   three-in-a-row proof, and then publishes `marketdata.server_offset_changed` (a warning).
3. The adopted offset is stored in `system_state`. After a restart it is used for displaying tick
   age, but reported as `persisted`, and **candles are not stored** until live ticks have confirmed
   it again in this run (the broker may have changed its clock while the backend was off).
4. Tick age is `bridge clock - tick UTC time`, so it does not depend on the backend computer's
   clock. Fresh is up to 10 s, delayed up to 60 s, stale beyond; a tick dated more than 5 s in the
   future is `clock_error`.

Candles (`marketdata/service.py`): a bar is stored only once the broker's own clock (the newest
tick time returned with the candles) has passed its end. Each row keeps the broker's timestamp,
which identifies the bar, the offset used, and `offset_basis`:

* `observed`: the bar opened after the offset was first measured, so the conversion is trustworthy;
* `assumed`: older history, converted on the assumption that the broker's clock did not change
  inside the fetched window. A daylight-saving change inside a backfill makes the earlier part wrong
  by an hour. The flag says so, and the stored `server_time` allows an exact repair once the
  broker's rule is known.

A stored row's time is never rewritten by a later sync. Before storing, the newest tick in the same
reply is compared with the measured offset: if they disagree, a change is under way and nothing is
stored until it is confirmed.

Sessions (Asia, London, New York) will be defined in UTC with their daylight-saving rules. The
dashboard (Stage 4) shows candle times and event times in the viewer's own browser time zone and
names the zone in the chart header; UTC appears in the full record of an event (`ts`). Sessions
are not drawn yet.

## 9. Security model

* Binds to `127.0.0.1` by default. Read endpoints carry no secrets and are unauthenticated, so do
  not expose the port beyond a trusted LAN without adding authentication.
* Mutating safety endpoints need `X-Admin-Token` (constant-time comparison), except engaging the
  kill switch and disarming. With no token configured they refuse (HTTP 503), they do not open.
* Secrets come from the environment, never from the repository or the event log.
* Failed authentication is audited without recording the token.

## 10. Technology notes and risks

| item | note |
| --- | --- |
| MetaTrader5 Python package | Windows only (confirmed: wheels exist for Python 3.12 to 3.14, version 5.0.6231). On the user's laptop with Python 3.14, `initialize()` succeeded on `VTMarkets-Demo` and a live `XAUUSD-VIP` tick was returned |
| Lightweight Charts | terms read in Stage 4: Apache-2.0 plus a requirement to credit TradingView and link to its site on the page users see. Met by the chart's attribution logo and the About tile on the Settings page; the licence texts ship in `THIRD-PARTY-NOTICES.txt`; see `NOTICE.md`. A test fails if the logo is switched off |
| PostgreSQL | not exercised yet (tests run on SQLite). Concurrent writers can expose event ids out of order. The fix is an advisory lock when staging events, to be added and tested when Postgres is first used |
| Migrations | Stage 2 creates tables directly. Alembic arrives before the first schema change on real data |
| Redis | declared in compose behind a profile. No code uses it yet |
| Docker | the compose and Dockerfile were written where no Docker daemon exists. Not run |
| Single process | the event wake-up is in-process. Several backend processes would need Redis fan-out |

## 11. Market data (Stage 3)

```
 Windows laptop                                        Mac (backend)
 +-------------------+   signed GET, plain HTTP   +--------------------------------------------+
 | MetaTrader 5      |<--------------------------| marketdata.client  (verifies every reply)  |
 | gt_bridge.py      |-------------------------->| marketdata.service                         |
 | (read only)       |   signed JSON reply       |   server clock: measure offset, persist    |
 +-------------------+                           |   ticks: freshness, state events           |
                                                 |   candles: complete bars only, UTC, upsert |
                                                 | api/market.py, api/health.py, event log    |
                                                 +--------------------------------------------+
```

State the backend reports (never a price it does not have):

| thing | values |
| --- | --- |
| connection | `not_configured`, `connected`, `disconnected` with a reason: `bridge_unreachable`, `mt5_unavailable`, `auth_failed`, `bad_response` |
| tick freshness | `fresh`, `delayed`, `stale`, `clock_error`, `unknown` (offset not measured) |
| server-time offset source | `observed`, `persisted`, `provisional`, `unknown` |
| `/api/health` broker | `ok`, `not_configured`, `disconnected`, `unavailable` (nobody asked the bridge recently) |
| `/api/health` market data | `ok`, `delayed`, `stale`, `clock_error`, `not_configured`, `unavailable` |

Events are published on real transitions only: `marketdata.connected`, `marketdata.disconnected`,
`marketdata.tick_fresh`, `marketdata.tick_stale`, `marketdata.server_offset_changed`, and
`marketdata.candles_synced` (manual syncs and the first backfill of each timeframe).

A background poller (default every 5 s, doubling up to 30 s while the bridge fails) keeps the state
current even when nobody is looking at the dashboard. Each cycle asks the bridge for health, then
the tick, and when due syncs candles (first a backfill, then the newest 120 bars). Setting
`GT_MARKET_POLL_SECONDS=0` switches it off.

Tick-by-tick storage is deliberately not done: only the latest tick is kept in memory. Stage 11
will decide what tick history the backtester needs.

## 12. Dashboard (Stage 4)

```
 Browser (React)                                   Backend (one process)
 +------------------------------------------+     +-----------------------------------------+
 | providers: Token > Activity > Live       | GET | /api/health   /api/safety               |
 |  pollers: chained timeouts, paused in a  |---->| /api/market/status|tick|symbol|candles  |
 |  hidden tab, data cleared after an error |     | /api/market/account   (admin token)     |
 |  ActivityStream: reconnects with         |<===>| /ws/activity                            |
 |  since=<last sequence number>            | WS  | /api/events                             |
 | pages: Overview, Live market, System     |     | static files at /   (GT_FRONTEND_DIR)   |
 |  logs, Settings, Macro, 8 placeholders   |     |                                         |
 +------------------------------------------+     +-----------------------------------------+
```

Layers in `terminal/frontend/src`: `api/` (the one request function, runtime parsers, the list of
endpoints, request types generated from the OpenAPI document), `lib/` (pure helpers: formatting,
event merge and filter, the plan for updating the chart, the stream client), `state/` (providers
and the poller), `components/`, `pages/`.

What each part asks the backend for:

| part | asks for | refresh |
| --- | --- | --- |
| every page (top bar, kill switch) | `GET /api/health`, `/api/safety`, `/api/market/status`, `/api/market/tick`; `GET /api/events` once (newest 300), then `WS /ws/activity?since=<last_seq>` | health 5 s, safety 4 s, status 4 s, tick 1.5 s. Also at once when a `safety.*` or `marketdata.*` event arrives |
| kill switch button | `POST /api/safety/kill-switch/engage`, no token | on click |
| Overview | `GET /api/market/account` with the admin token, only after a token has been entered | 10 s |
| Live market | `GET /api/market/candles?timeframe=&limit=600`, `GET /api/market/symbol`; `POST /api/market/candles/sync` with the token (a button). Only while at least one kind of mark is ticked: `GET /api/analysis/{timeframe}/overlay?limit=600` (no token) | candles 5 s, symbol 60 s, overlay 10 s |
| Analysis | `GET /api/analysis/mtf?limit=600`, `GET /api/analysis/{timeframe}?limit=600` for the chosen timeframe, `GET /api/market/symbol` (all GET, no token) | all timeframes 15 s, one timeframe 10 s |
| Macro (Stage 6) | `GET /api/macro/series`, `/api/macro/calendar`, `/api/macro/bias`, `/api/macro/restriction` (all GET, no token) | series 60 s, calendar 30 s, bias 60 s, restriction 15 s |
| System logs | nothing of its own: it shows the list that the stream keeps (newest 1000) | live |
| Settings | `POST /api/safety/mode` and `POST /api/safety/kill-switch/release` with the token (buttons) | on click |
| the eight pages with no backend yet | nothing | none |

A test walks all fourteen pages and fails if the dashboard asks for an address that is not an
operation in the backend's OpenAPI document, or changes anything on the server merely by looking.

How data is shown (each rule has a test):

* A reply is checked against the shape the dashboard expects. A reply of the wrong shape is shown
  as an error and the previous value is dropped. A field the backend does not report is shown as
  "Not reported" or "Not available", never as zero.
* A poll that fails clears its data. The candle chart is the one exception: it keeps its last
  candles beside the error, because stored candles are still true history.
* Price: when there is no tick the page says "No live price", gives the reason, and shows the last
  known tick only when it is labelled as such with its age. A tick that is not `fresh` fades and
  says how old it is. The bid line on the chart is dashed; when the tick is not usable it is grey
  and labelled "Bid, not live".
* Candles: closed candles only, as the backend stores them, drawn in the viewer's time zone.
  Candles whose `offset_basis` is `assumed` are drawn hollow, and the footer says how many and why.
* Activity: the newest 300 events are loaded, then the stream is opened at `since=<last_seq>`.
  Events already seen are dropped. After a drop the client reconnects (waiting 1 s, then 2, 4, 8,
  at most 15) and asks again from the last number it saw. 45 s of silence counts as a dead link.
  A `cursor_reset` clears the list and reloads the history.
* Controls: the two live modes are shown disabled and have no handler; the other modes need the
  token; engaging the kill switch needs none; there is no control that arms live trading.

Browser-side security: the admin token is held in React state only (no storage, no cookie, not in
the address) and is sent only in the `X-Admin-Token` header. Nothing in the dashboard writes to
browser storage (a test reads the source). The built page loads only its own script and
stylesheet. **Not done:** a `Host` header allowlist on the backend against DNS rebinding, and a
Content-Security-Policy header.

Serving: with `GT_FRONTEND_DIR` set, the backend mounts that folder at `/` after every API and
WebSocket route, so those win. An unknown `/api/...` address is a 404 and not the page, and path
traversal is refused. Without the setting nothing is served; `npm run dev` proxies `/api` and `/ws`
to the backend instead.

## 13. Technical analysis (Stage 5)

```
 stored candles (stage 3)          goldterm.analysis (pure)                          API (read only)
 +--------------------------+     +--------------------------------------------+    +-------------------------+
 | core.market.read_candles |---->| bars: validated, oldest first              |    | GET /api/analysis/{tf}  |
 | one timeframe, newest    |     | indicators -> structure -> regime -> levels|--->| GET /api/analysis/mtf   |
 | `limit` bars             |     | mtf: votes, weights, conflicts, setup      |    | no token, no side effect|
 +--------------------------+     +--------------------------------------------+    +-------------------------+
```

The package is arithmetic on bars it is handed. A test reads its source and fails if it imports anything
but `math`, `dataclasses`, `typing`, `__future__` and its own modules, or uses the names `open`, `eval`, `exec`,
`compile` or `__import__`.
Every number can be recomputed from the OHLC plus the parameters, and the API echoes the parameters with every
answer (`analysis.parameters` for one timeframe, `analysis_parameters` for the multi-timeframe report). Formulas, conventions, parameters and limits: `docs/indicators.md`.

| endpoint | answers |
| --- | --- |
| `GET /api/analysis/{timeframe}?limit=` (1 to 5000, default 500) | every indicator, the structure and the volatility regime as they stood at the close of the newest stored candle of that timeframe. `status` is `ok` or `insufficient_data` |
| `GET /api/analysis/mtf?limit=` | one bias per timeframe, the weighted overall view, conflicts between timeframes, the M15 sweep with its M5 confirmation, the previous day and week levels, and fixed-template assessment text |
| `GET /api/analysis/{timeframe}/overlay?limit=` | the numbers the dashboard chart draws, from the same stored candles and the same code as the analysis: each candle's time, one list of EMA values per period (`null` until computable), the confirmed swings, structure breaks, liquidity sweeps, equal levels, the dealing range and the previous day and week levels (with `days_back`, how many broker days the daily candle is before the analysed candle). Candles that fail validation give 503 `invalid_candles`, never a drawing |

All three are read only and need no token, like the other read endpoints. `GT_MTF_WEIGHTS` sets how much each
timeframe counts (default D1 0.30, H4 0.25, H1 0.20, M15 0.15, M5 0.10).

What it does when data is missing or wrong (never a guess):

* A value that needs more bars than exist is `null`. Nothing is filled in.
* No stored candles for a timeframe: `status: insufficient_data` with a warning, and `analysis: null`.
* Stored candles that fail validation (a bar outside its own range, times out of order, a negative volume) are
  refused with HTTP 503 `{"state": "invalid_candles", ...}`. They are not repaired.
* Candles stored with an `assumed` broker offset are counted in `assumed_offset_bars` and named in `warnings`.

No look-ahead: every structural event carries the index of the bar at which it first became known (a swing at
bar i is known at bar i + `swing_strength`, a fair value gap when its third candle closes, a break at its closing
candle, a failed breakout at the bar that fails it), and `Analysis.at(t)` reports only what was known at t. Three
tests hold this: garbage written over every bar after t changes nothing at or before t; analysing a prefix of
the series gives the same answer as the full series read at that bar; and deliberately leaky versions of the
code are caught by the same tests.

The multi-timeframe report follows the roles D1 direction, H4 major structure, H1 intraday bias, M15 setup and
M5 entry confirmation. Indicators that move together are not counted as separate confirmations: each
timeframe gets one vote per family (trend, momentum, structure), and the members of a family must agree for the
family to vote. Bollinger, ATR, ADX and VWAP describe conditions and never vote. Each conflict names the
higher and the lower timeframe with their biases. A setup is the latest M15 liquidity sweep within 12 bars,
confirmed by an M5 structure break
in the same direction whose candle opens at or after the sweep candle's close. The assessment is picked from
nine fixed templates, so it can only say what the numbers say.

Nothing here approves, sizes or sends an order, and the layering test gives `analysis` no import path to
the risk engine, the execution side, the safety kernel or the AI side. The risk engine (Stage 9) is not built
yet. The dashboard draws this data on the Live market chart (six kinds of mark, each ticked by the person, nothing
by default) and shows it on its Analysis page; it holds no analysis logic of its own and refuses a reply whose
shape it does not recognise. If the newest complete daily candle is more than 4 days before the analysed candle the
page says the previous day levels are out of date and the chart labels the day lines with their age. **Not done:** a
run over a long history of real broker candles, and a look at the chart marks by you on your own screen.

## 14. Macro intelligence (Stage 6)

```
 FRED (your own key) --> providers/fred.py --+
                                             |--> service.py (one in-memory snapshot,  --> bias.py         --> GET /api/macro/bias
 your calendar CSV ---> providers/            |     refreshed at most every 15 minutes)   restrictions.py --> GET /api/macro/restriction
                        calendar_file.py ----+                                                              GET /api/macro/series, /calendar
```

Everything is in `goldterm.macro`, which imports only the standard library and nothing else from the terminal.
Only `providers/fred.py` and `providers/calendar_file.py` touch the network or the file system, and nothing in the
package opens a file for writing or reads the wall clock (the clock is handed in). `bias.py` and
`restrictions.py` are pure functions of the data and the time they are given. Layering tests enforce all of
this and also forbid `goldterm.agent`, `goldterm.analysis` and `goldterm.marketdata` from importing it.

Rules the design follows, with the reason:

* **No FRED content is stored.** FRED's terms forbid it. The service holds one snapshot in memory, refetches
  before serving anything older than `GT_MACRO_REFRESH_SECONDS`, and shows "unavailable" if a fetch fails
  instead of serving the previous numbers.
* **The agent cannot import it.** FRED forbids use of its API in connection with AI or machine learning systems.
  Stage 7 has to decide whether and how any macro result may reach the agent.
* **The bias is a written rule, not a model.** One vote per family (rates, dollar, Fed policy, data surprises),
  weights 0.30, 0.25, 0.20, 0.25, a threshold of 0.4, and `insufficient_data` when fewer than two families can
  vote. Stale or unavailable series do not vote. Every vote lists its data points. Thresholds and the way a
  surprise is read are in `docs/macro.md`.
* **The news restriction fails closed.** `restricted` when a high-impact release is inside its window (even if
  the calendar is old), `unknown` when the calendar is missing, stale, partly unreadable or too short, `clear`
  only when none of that holds. Stage 9 must treat `unknown` like `restricted`.
* **Nothing is invented.** No default values, no estimated release times, no AI-written news. A calendar row
  that cannot be read is rejected with its line number.

| endpoint | answers |
| --- | --- |
| `GET /api/macro/series` | the twelve series with state, reason, source, latest and previous value, change and recent history; the topics not provided; the FRED notice and link when FRED is the source |
| `GET /api/macro/calendar?days_back=7&days_ahead=14` | releases from the file, rejected rows, the file's state and time |
| `GET /api/macro/bias` | the bias, the score, the votes by family, the factors and their data, what could not be read |
| `GET /api/macro/restriction` | `clear`, `restricted` or `unknown`, the reason, the releases in force and the next release |

All four are read only, need no token, and the dashboard asks for them with GET and no token. The health
entry `macro` reads `not_configured`, `ok`, `delayed` or `unavailable`, and never fetches. Events:
`macro.provider_unavailable`, `macro.provider_recovered` and `macro.restriction_changed`, each only when the
state really changes. **Not done:** a run against the real FRED service and a real calendar file.
