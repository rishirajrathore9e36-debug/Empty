# Gold Terminal

A local-first XAUUSD (gold) trading terminal, built in stages on top of the audited
day-trader-skill repository (attribution and licence: `../NOTICE.md`).

**Paper trading is the default. Live trading is not implemented yet.** Stage 2 contains no market
data, no broker connection and no AI. `/api/health` reports that plainly instead of pretending.

## Where things stand

| stage | scope | status |
| --- | --- | --- |
| 1 | repository audit, architecture, roadmap (`docs/01` to `docs/05`) | done |
| 2 | backend foundation: database, event log, WebSocket, safety kernel, pinned legacy adapter | done and tested |
| 3 to 12 | MT5 bridge, dashboard, technical analysis, macro, Claude agent, strategies, independent risk, paper execution, backtesting, live execution | not started |

Start with `docs/05-roadmap.md`: it lists the stages and what is needed from you next.

## What was verified (2026-12-01)

| check | how to re-run | result |
| --- | --- | --- |
| the original 315 tests, including the repo-wide no-em-dash rule | `python3 -m unittest discover -s tests` (repo root) | pass |
| backend tests | `cd terminal/backend && python3 -m pytest` | 137 pass |
| legacy scripts are the audited bytes | `python3 terminal/scripts/pin_legacy.py --check` | all 11 match |
| 20 deliberate breakages of safeguards (kill switch ignored, token not compared, arm code leaked, live mode selectable without the server flag, ...) | `python3 terminal/scripts/mutation_check.py` | the suite caught all 20 |
| a real uvicorn process with a real WebSocket client, including a real restart | `pip install websockets`, then `python3 terminal/scripts/smoke_server.py` | 19 of 19 |

The backend tests cover: settings validation; the persisted, append-only event log; every branch
of the order guard (mode, venue, server flag, arming, account kind, approval, kill switch, fail
closed on unreadable state or database); the arming flow (one-time code, wrong codes, expiry,
disarm on mode change and restart); token enforcement on the HTTP API; WebSocket replay,
resume, filtering, heartbeat and origin refusal; the pinned legacy loader; the legacy RSI, ATR and
Time Machine simulator against independent implementations; and the import rules between packages.

## Safety defaults, enforced on the server

* Default mode is `paper`. The default mode can never be a live-capable one.
* Live-capable modes (`manual_approval`, `automated_live`) can be selected only if the server was
  started with `GT_ALLOW_LIVE=true`. Selecting one arms nothing.
* Arming needs the admin token **and** a one-time code that is printed in the server's own log and
  never sent over HTTP. Arming expires (default 15 minutes) and is cleared by the kill switch, any
  mode change and every restart.
* Live orders are limited to demo accounts until `GT_ALLOW_REAL_ACCOUNT=true`.
* The kill switch is read from the database on every guard call, so it stops the next order
  immediately. Unreadable state counts as engaged. Anyone can engage it. Releasing needs the token.
* No admin token configured means admin actions are refused, not open.
* Nothing here places an order yet. `guard_order_submission` is the single check the execution
  service (Stage 10) must call before any order leaves.

## Run it

```
cd terminal/backend
python3 -m pip install -e ".[dev,ws]"
python3 -m pytest
GT_ADMIN_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')" \
  python3 -m uvicorn goldterm.app:create_app --factory --host 127.0.0.1 --port 8000
```

`http://127.0.0.1:8000/docs` shows the API. The first run creates `goldterm.db` (SQLite) in the
current folder, which is git-ignored.

| setting | default | meaning |
| --- | --- | --- |
| `GT_DATABASE_URL` | `sqlite:///./goldterm.db` | database (PostgreSQL URL for Docker) |
| `GT_DEFAULT_MODE` | `paper` | mode after every restart. Live-capable modes are refused |
| `GT_ALLOW_LIVE` | `false` | lets live-capable modes be selected and armed |
| `GT_ALLOW_REAL_ACCOUNT` | `false` | lets live orders go to a non-demo account |
| `GT_ADMIN_TOKEN` | none | at least 16 characters. Needed to release the kill switch, change mode, arm |
| `GT_ARM_TTL_SECONDS` | `900` | how long an arming lasts |
| `GT_ARM_CODE_TTL_SECONDS` | `120` | how long the one-time code is valid |
| `GT_ARM_MAX_ATTEMPTS` | `5` | wrong codes before the challenge is destroyed |
| `GT_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | browser origins allowed on the WebSocket |
| `GT_WS_HEARTBEAT_SECONDS` | `15` | idle heartbeat on `/ws/activity` |
| `GT_LEGACY_ROOT` | repository root | where the audited `trader-*` scripts are |

| endpoint | token | what it does |
| --- | --- | --- |
| `GET /api/health` | no | what works and what is not connected |
| `GET /api/events` | no | the activity log (`since`, `limit`, `type_prefix`, `level`) |
| `WS /ws/activity?since=N` | no, origin checked | replay after N, then live |
| `GET /api/safety` | no | mode, kill switch, arming |
| `POST /api/safety/kill-switch/engage` | no | stop new orders now; disarms live |
| `POST /api/safety/kill-switch/release` | yes | release; resets a live mode to the default |
| `POST /api/safety/mode` | yes | change mode (live modes need `GT_ALLOW_LIVE`) |
| `POST /api/safety/live/request-arm` | yes | prints the one-time code in the server log |
| `POST /api/safety/live/arm` | yes | arm with that code |
| `POST /api/safety/live/disarm` | no | disarm |

Send the token as the `X-Admin-Token` header.

## Known limits and what is not verified

* **Docker.** `docker-compose.yml` and `backend/Dockerfile` were written where no Docker daemon
  exists. They have not been built or started.
* **PostgreSQL.** Never exercised. All tests ran on SQLite. `docs/04` notes the one known
  difference (concurrent writers) and its planned fix.
* **No broker, no market data, no AI, no front end** yet. Anything about them is design only.
* **The audit is not line by line.** Parallel audit agents were rate-limited, so the load-bearing
  functions were read directly instead. The exact coverage is stated in `docs/01` section 10.
* **Approvals.** Manual-approval mode denies everything until Stage 10 supplies a real approval
  store. The default verifier approves nothing.
* **Kill switch and closing orders.** While engaged, the guard denies all submissions, including
  ones that close a position. Positions keep their broker-side stop and target. Whether to add a
  separately authenticated "flatten" command is an open question for you (docs/04 section 5.4).
* **Read endpoints are unauthenticated.** The server binds to loopback by default. Do not expose
  it beyond a trusted network without adding authentication.
* **Single process.** The WebSocket wake-up is in-process. Several backend processes would need
  the Redis fan-out planned for Stage 3.
* **No migrations yet.** Tables are created directly. Alembic comes before the first schema change
  on real data.
* **One test warning.** With the newest Starlette, pytest prints a deprecation notice about the
  `httpx` test client (it suggests `httpx2`). It does not affect any result. The suggested switch
  has not been tried.
* **This is not investment advice.** Nothing here has been run against a broker or live data.

## Needed from you (details in `docs/05-roadmap.md`)

1. A Windows machine or VM that can run MetaTrader 5, and a VT Markets **demo** account (Stage 3).
2. The exact gold symbol name at VT Markets and the broker's server time zone (Stage 3).
3. Which macro data providers and API keys to use (Stage 6).
4. An Anthropic API key and the model to use (Stage 7).
5. Your risk numbers: risk per trade, daily and weekly loss, drawdown, open positions (Stage 9).
6. Whether PostgreSQL in Docker is acceptable on your Mac, or SQLite is enough for now.
