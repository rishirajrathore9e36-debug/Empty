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
| `frontend` | browser on the Mac | thirteen-page dashboard (React, TypeScript, Tailwind, Lightweight Charts) | 4 |
| `backend` | Mac, native or Docker | modular monolith: API, WebSocket, analysis, agent, risk, execution | 2 (skeleton, safety kernel, events **built**) |
| `postgres` | Docker | system of record | 2 (compose file written, **not run**) |
| `redis` | Docker | tick cache and fan-out between processes | 3 (declared, off by default) |
| `mt5-bridge` | Windows PC or VM on the LAN | the only process holding an MT5 session; narrow signed API; its own hard limits | 3 |
| MetaTrader 5 terminal | same Windows machine | VT Markets account session | 3 |
| Anthropic API | internet | Claude calls for the agent | 7 |
| macro providers | internet | economic series and calendar (none chosen yet) | 6 |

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
    docs/                         01 to 05 (this audit and plan)
    scripts/pin_legacy.py         records or checks SHA-256 pins of the audited legacy scripts
    scripts/mutation_check.py     breaks each safeguard in a scratch copy, expects the tests to fail
    scripts/smoke_server.py       drives a real uvicorn process over HTTP and WebSocket
    backend/
      pyproject.toml
      Dockerfile                  written, not run
      goldterm/
        config.py                 settings from environment, safe defaults            (built)
        timeutil.py               UTC helpers                                         (built)
        core.py                   wires engine, bus, safety kernel                    (built)
        app.py                    FastAPI factory                                     (built)
        db/                       engine, models (events, system_state)               (built)
        events/                   persisted event bus                                 (built)
        safety/                   modes, kill switch, live arming, order guard        (built)
        legacy/                   pinned loader, oracles over the old scripts         (built)
        api/                      health, events, safety, WebSocket                   (built)
        marketdata/               bridge client, freshness, candles                   stage 3
        analysis/                 indicators, structure, multi-timeframe              stage 5
        macro/                    providers, calendar, bias                           stage 6
        agent/                    tools, workflow, proposal schema                    stage 7
        strategies/               ten strategy plugins                                stage 8
        risk/                     independent risk engine, sizing                     stage 9
        execution/                ledger, paper venue, reconciliation                 stage 10
        backtest/                 replay, walk-forward, resampling                    stage 11
      tests/
    mt5-bridge/                   Windows-side service                                stage 3
    frontend/                     React application                                   stage 4
```

Import rules, enforced by `tests/test_layering.py` **(built)**:
`agent` may not import `execution`, `safety`, `risk`, `api`, `db`, `legacy`. `risk` may not import
`agent` or `execution`. `safety`, `events`, `db` and `legacy` sit at the bottom and may not import
anything above them (`safety` may use `db` and `events`). Nothing outside `legacy/loader.py` may use
`exec`, `eval`, `compile`, `__import__`, `importlib` or edit `sys.path`.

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

### 5.6 MT5 bridge security (stage 3, proposed)

* Listens on one LAN address only, with a source address allowlist.
* Every request is signed with HMAC-SHA256 over method, path, body hash, timestamp and nonce.
  Clock skew limit and a nonce cache give replay protection. TLS with a pinned certificate is
  recommended because signatures give integrity, not secrecy.
* Separate keys for read endpoints and trade endpoints.
* Bridge hard limits independent of the backend: maximum lots per order and in total, symbol
  allowlist, orders per minute, a halt file that blocks every trade endpoint, and a refusal of real
  accounts unless explicitly enabled on the Windows side.

## 6. Data model

| table | purpose | stage |
| --- | --- | --- |
| `events` | append-only activity and audit log, one row per real event **(built)** | 2 |
| `system_state` | persisted mode, kill switch, arming state **(built)** | 2 |
| `candles`, `symbols`, `account_snapshots` | market and account data from MT5 | 3 |
| `macro_observations`, `calendar_events` | macro data with source and timestamps | 6 |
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

Every timestamp is UTC. The MT5 server clock is offset from UTC and shifts with daylight saving;
Stage 3 detects the offset from live ticks and stores UTC. Sessions (Asia, London, New York) are
defined in UTC with their daylight-saving rules. The dashboard shows the user's own zone
(Asia/Calcutta) next to UTC.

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
| MetaTrader5 Python package | expected to be Windows-only. Confirm in Stage 3 |
| Lightweight Charts | licence requires attribution. Verify the exact terms in Stage 4 |
| PostgreSQL | not exercised yet (tests run on SQLite). Concurrent writers can expose event ids out of order. The fix is an advisory lock when staging events, to be added and tested when Postgres is first used |
| Migrations | Stage 2 creates tables directly. Alembic arrives before the first schema change on real data |
| Redis | declared in compose behind a profile. No code uses it yet |
| Docker | the compose and Dockerfile were written where no Docker daemon exists. Not run |
| Single process | the event wake-up is in-process. Several backend processes would need Redis fan-out |
