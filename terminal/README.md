# Gold Terminal

A local-first XAUUSD (gold) trading terminal, built in stages on top of the audited
day-trader-skill repository (attribution and licence: `../NOTICE.md`).

**Paper trading is the default. Live trading is not implemented yet.** There is no order code
anywhere: the MT5 bridge is read only. Market data flows in only when you configure the bridge,
and `/api/health` says plainly what is and is not connected instead of pretending.

## Where things stand

| stage | scope | status |
| --- | --- | --- |
| 1 | repository audit, architecture, roadmap (`docs/01` to `docs/05`) | done |
| 2 | backend foundation: database, event log, WebSocket, safety kernel, pinned legacy adapter | done and tested |
| 3 | read-only MT5 bridge, real ticks and candles, broker-clock correction, freshness, disconnect detection | built and tested against a test double; **real-terminal proof pending** (needs your laptop run) |
| 4 to 12 | dashboard, technical analysis, macro, Claude agent, strategies, independent risk, paper execution, backtesting, live execution | not started |

Start with `docs/05-roadmap.md`: it lists the stages and what is needed from you next.

## What was verified (2026-12-03)

| check | how to re-run | result |
| --- | --- | --- |
| the original 315 tests, including the repo-wide no-em-dash rule | `python3 -m unittest discover -s tests` (repo root) | pass |
| backend tests | `cd terminal/backend && python3 -m pytest` | 377 pass |
| legacy scripts are the audited bytes | `python3 terminal/scripts/pin_legacy.py --check` | all 11 match |
| 52 deliberate breakages of safeguards (kill switch ignored, token not compared, live mode selectable without the server flag, broker time not corrected to UTC, a forming candle stored, an unsigned bridge reply accepted, the bridge answering POST or skipping its signature check, ...) | `python3 terminal/scripts/mutation_check.py` (about 7 minutes; `--shard=I/N` runs parts side by side) | the suite caught all 52 |
| a real uvicorn process with a real WebSocket client, including a real restart | `pip install websockets`, then `python3 terminal/scripts/smoke_server.py` | 19 of 19 |
| the real backend and the real `gt_bridge.py` as separate processes over real sockets, **with the MT5 test double behind the bridge**: time correction, candles in the database, unplugging and replugging the bridge, clean shutdown | `pip install -e "terminal/backend[dev,ws]"`, then `python3 terminal/scripts/smoke_market.py` | 21 of 21 |

The backend tests cover: settings validation; the persisted, append-only event log; every branch
of the order guard (mode, venue, server flag, arming, account kind, approval, kill switch, fail
closed on unreadable state or database); the arming flow (one-time code, wrong codes, expiry,
disarm on mode change and restart); token enforcement on the HTTP API; WebSocket replay,
resume, filtering, heartbeat and origin refusal; the pinned legacy loader; the legacy RSI, ATR and
Time Machine simulator against independent implementations; and the import rules between packages.

Stage 3 adds tests that run the real `gt_bridge.py` and the real client over localhost HTTP: signing
(both copies of the code agree byte for byte), forged, replayed, unsigned and tampered replies,
clock skew, wrong key, source-address and symbol allow-lists, every non-GET method, MT5 down and
recovering, NaN handling; the broker-clock measurement (confirmation, repeated ticks, stale ticks,
a daylight-saving style jump and the guarantee that no candle marked `observed` is ever misplaced);
tick freshness and its events; candle completeness, idempotence, malformed and impossible bars;
health, the API and the background poller. **The MT5 side of all of this is a test double** that
returns what the MetaTrader5 documentation says it returns (`backend/tests/fakemt5.py`). Passing
proves the code follows that contract, not that it works against your terminal.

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
| `GT_BRIDGE_URL` | none | address of the MT5 bridge, for example `http://192.168.1.10:8765`. Without it (and the key) there is no market data and nothing is estimated |
| `GT_BRIDGE_READ_KEY` | none | shared secret of at least 32 characters, the same one the bridge uses |
| `GT_SYMBOL` | `XAUUSD` | the broker's exact gold symbol, for example `XAUUSD-VIP` |
| `GT_TICK_FRESH_SECONDS` | `10` | a tick this young or younger is `fresh` |
| `GT_TICK_STALE_SECONDS` | `60` | older than this is `stale` (between the two: `delayed`) |
| `GT_BRIDGE_TIMEOUT_SECONDS` | `5` | how long to wait for the bridge before calling it unreachable |
| `GT_MARKET_POLL_SECONDS` | `5` | background poll interval. `0` switches the poller off. It doubles (up to 30 s) while the bridge fails |
| `GT_CANDLE_SYNC_SECONDS` | `60` | how often the poller refreshes candles. `0` switches automatic syncing off |
| `GT_CANDLE_TIMEFRAMES` | `M1,M5,M15,H1,H4,D1` | which timeframes to keep (M30 is also allowed) |
| `GT_CANDLE_BACKFILL` | `1000` | candles fetched the first time each timeframe is synced (1 to 5000) |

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
| `GET /api/market/status` | no | connection state, bridge and account kind, server-clock state, last known tick with its age |
| `GET /api/market/tick` | no | the latest real tick with its freshness, or a 503 with the reason (never a made-up price) |
| `GET /api/market/symbol` | no | the symbol specification from the broker |
| `GET /api/market/account` | yes | balance, equity, margin (login masked) |
| `GET /api/market/candles?timeframe=&limit=` | no | stored candles, oldest first, each with its `offset_basis` |
| `POST /api/market/candles/sync` | yes | fetch and store candles now: `{"timeframe": "M1", "count": 500}` |

Send the token as the `X-Admin-Token` header.

## Known limits and what is not verified

* **Docker.** `docker-compose.yml` and `backend/Dockerfile` were written where no Docker daemon
  exists. They have not been built or started.
* **PostgreSQL.** Never exercised. All tests ran on SQLite. `docs/04` notes the one known
  difference (concurrent writers) and its planned fix.
* **No AI and no front end** yet. Anything about them is design only.
* **MT5 is verified only against a test double so far.** The bridge and the market data layer are
  tested end to end with real processes and sockets, but the MetaTrader5 module behind the bridge
  is a stand-in. Nothing has yet run against your terminal. `python gt_bridge.py --symbols
  XAUUSD-VIP --check` on your laptop is the first real test, and I expect it may reveal
  differences from the documentation.
* **Broker time.** MT5 reports the broker's server time as if it were UTC (about two hours ahead on
  your server in winter). The system measures the offset from live ticks and corrects it. History
  fetched before the first measurement is converted on the assumption that the broker's clock did
  not change, and is flagged `assumed` per candle. A daylight-saving change inside such a window
  would misplace the earlier part by an hour. Whether and when VT Markets changes its clock is not
  known yet: it will be observed, not guessed.
* **Candles are stored only when the offset has been confirmed by live ticks in the current run**,
  so nothing is stored while the market is closed and the backend has just started. That is
  deliberate.
* **The bridge channel is signed but not encrypted.** Use it on a network you trust.
* **No tick history and no deal history** are stored yet.
* **The audit is not line by line.** Parallel audit agents were rate-limited, so the load-bearing
  functions were read directly instead. The exact coverage is stated in `docs/01` section 10.
* **Approvals.** Manual-approval mode denies everything until Stage 10 supplies a real approval
  store. The default verifier approves nothing.
* **Kill switch and closing orders.** While engaged, the guard denies all submissions, including
  ones that close a position. Positions keep their broker-side stop and target. Whether to add a
  separately authenticated "flatten" command is an open question for you (docs/04 section 5.4).
* **Most read endpoints are unauthenticated.** The server binds to loopback by default. Do not
  expose it beyond a trusted network without adding authentication. The account snapshot and candle
  syncing are the exceptions: they need the admin token.
* **Single process.** The WebSocket wake-up and the latest-tick state are in-process. Several
  backend processes would need a Redis fan-out (not built, not needed yet).
* **No migrations yet.** Tables are created directly. Alembic comes before the first schema change
  on real data.
* **One test warning.** With the newest Starlette, pytest prints a deprecation notice about the
  `httpx` test client (it suggests `httpx2`). It does not affect any result. The suggested switch
  has not been tried.
* **This is not investment advice.** Nothing here has been run against a broker or live data.

## Market data quick start

1. Windows laptop: follow `mt5-bridge/README.md` (check, key, firewall rule, start the bridge).
2. Mac: set `GT_BRIDGE_URL`, `GT_BRIDGE_READ_KEY` and `GT_SYMBOL=XAUUSD-VIP`, start the backend as
   under "Run it" (it needs Python 3.11 or newer), then open
   `http://127.0.0.1:8000/api/market/status`, `/api/market/tick` and `/api/health`.
3. After about 15 seconds the first ticks have confirmed the broker's clock and candles start to
   appear in `/api/market/candles?timeframe=M1`.

## Needed from you (details in `docs/05-roadmap.md`)

1. **Now (Stage 3 proof):** run `python gt_bridge.py --symbols XAUUSD-VIP --check` on the laptop and
   send me the output; then run the bridge and the backend together and send me
   `/api/market/status`, `/api/market/tick` and the last events from `/api/events?type_prefix=marketdata.`.
2. Which macro data providers and API keys to use (Stage 6).
3. An Anthropic API key and the model to use (Stage 7).
4. Your risk numbers: risk per trade, daily and weekly loss, drawdown, open positions (Stage 9).
5. Whether PostgreSQL in Docker is acceptable on your Mac, or SQLite is enough for now.
