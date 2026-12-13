# Gold Terminal

A local-first XAUUSD (gold) trading terminal, built in stages on top of the audited
day-trader-skill repository (attribution and licence: `../NOTICE.md`).

**Paper trading is the default. Live trading is not implemented yet.** There is no order code
anywhere: the MT5 bridge is read only. Market data flows in only when you configure the bridge,
and `/api/health` says plainly what is and is not connected instead of pretending. The dashboard
shows only what the backend reports: where there is no data it says so, and it never draws a
price, a figure or a candle that the backend did not send.

## Where things stand

| stage | scope | status |
| --- | --- | --- |
| 1 | repository audit, architecture, roadmap (`docs/01` to `docs/05`) | done |
| 2 | backend foundation: database, event log, WebSocket, safety kernel, pinned legacy adapter | done and tested |
| 3 | read-only MT5 bridge, real ticks and candles, broker-clock correction, freshness, disconnect detection | built and tested. **Partly proven on your real VT Markets demo account (2026-12-03):** the bridge on your laptop and the backend on your Mac gave a connected state, fresh real ticks and a measured broker-clock offset of +2 hours. Not yet seen on real hardware: candles stored from the real terminal, unplugging the network, a market close |
| 4 | real-time dashboard: overview, live market with a candlestick chart, system logs, settings; nine more pages that say "Not available" until their stage (eight since Stage 6 made Macro live) | built and tested (below). **Not yet opened by you on your real setup** |
| 5 | technical analysis and market structure: EMA, RSI, MACD, ATR, Bollinger, Stochastic, ADX, VWAP; swings, BOS, CHoCH, fair value gaps, order blocks, liquidity sweeps, premium and discount, previous day and week levels; a multi-timeframe report; three read-only endpoints (one timeframe, all timeframes, and the numbers behind the chart overlay). The dashboard draws it on the Live market chart, six kinds of mark you tick, and has an Analysis page | built and tested (below). **Not yet run on real candles from your terminal, and the chart marks have not been seen by you on your screen** |
| 6 | macro intelligence: yields, the dollar, Fed policy and VIX from FRED (your own free key); an economic calendar from a CSV you supply; a rule-based bias for gold with the data behind every vote; a news restriction that says `unknown`, not `clear`, when it cannot tell; four read-only endpoints and a Macro page (`docs/macro.md`) | built and tested (below). **The FRED adapter has never run against the real FRED, and no real calendar file has been read.** Nothing from FRED is stored (its terms), and the agent package may not import the macro package (FRED forbids use for AI systems) |
| 7 to 12 | Claude agent, strategies, independent risk, paper execution, backtesting, live execution | not started |

Start with `docs/05-roadmap.md`: it lists the stages and what is needed from you next.

## What was verified (2026-12-13, unless a row says otherwise)

| check | how to re-run | result |
| --- | --- | --- |
| the original 315 tests, including the repo-wide no-em-dash rule | `python3 -m unittest discover -s tests` (repo root) | pass |
| backend tests | `cd terminal/backend && python3 -m pytest` | 1,039 pass |
| legacy scripts are the audited bytes | `python3 terminal/scripts/pin_legacy.py --check` | all 11 match |
| 52 deliberate breakages of safeguards (kill switch ignored, token not compared, live mode selectable without the server flag, broker time not corrected to UTC, a forming candle stored, an unsigned bridge reply accepted, the bridge answering POST or skipping its signature check, ...) | `python3 terminal/scripts/mutation_check.py` (about 25 minutes now that the suite is larger, with two `--shard=I/2` parts side by side) | the suite caught all 52 (re-run 2026-12-13, after the Stage 6 changes to the settings, core, app and health files, in four `--shard=I/4` parts of about 6 minutes each) |
| 286 deliberate breakages of the technical analysis and of the chart overlay numbers: a wrong smoothing constant, a close read where a wick is needed, a value taken from a later bar, a flipped sign, a boundary moved by one; plus 7 files that read the clock, use random numbers, open files or import the database, safety, risk or order code | `python3 terminal/scripts/mutation_check_analysis.py` (several minutes; `--shard=I/N` runs parts side by side) | the tests caught all 286 and all 7 files (run 2026-12-12, in three parts) |
| a real uvicorn process with a real WebSocket client, including a real restart | `pip install websockets`, then `python3 terminal/scripts/smoke_server.py` | 19 of 19 |
| the real backend and the real `gt_bridge.py` as separate processes over real sockets, **with the MT5 test double behind the bridge**: time correction, candles in the database, unplugging and replugging the bridge, clean shutdown | `pip install -e "terminal/backend[dev,ws]"`, then `python3 terminal/scripts/smoke_market.py` | 21 of 21 |
| dashboard unit and component tests, in jsdom against a pretend backend | `cd terminal/frontend && npm install && npm test` | 340 pass (17 files). The chart itself is replaced by a stand-in in these tests, so what is really drawn on it is checked only by the real-browser run below |
| dashboard type check and production build | `npm run build` (in `terminal/frontend`) | pass |
| the dashboard's API types match the backend's OpenAPI document | `python3 terminal/scripts/export_openapi.py --check` | up to date |
| the licence notices shipped with the dashboard match the installed libraries | `python3 terminal/scripts/third_party_notices.py --check` | up to date |
| 58 deliberate breakages of the dashboard (22 of them on the Macro page: the FRED notice hidden, a stale value shown as current, any address turned into a link, a change losing its sign, the list of what is not provided hidden, ...; and the older ones: live modes made clickable, an old price kept after an error, the admin token sent when there is none, candles drawn under the wrong timeframe, the chart's TradingView logo switched off, the Analysis page showing another timeframe's numbers, a mark drawn above the wrong candle, previous day levels from a weeks-old daily candle called normal, ...) | `python3 terminal/scripts/mutation_check_frontend.py` (a few minutes) | the tests caught all 58 (run 2026-12-13; the dashboard's source was restored and compared afterwards) |
| the real backend and the real `gt_bridge.py` (MT5 test double behind it) **driven by a real headless Chromium**: fourteen pages, the Macro page (with a **synthetic** calendar file and no macro provider, so every series says unavailable), live price and chart, each kind of analysis mark on the chart (counted in canvas pixels before and after ticking it, and removed again by unticking), the Analysis page compared with the backend's own numbers, the activity stream, the kill switch from the header, token gating, unplugging and replugging the bridge, reload. The test double only has flat constant prices, so this run writes **synthetic** seeded random-walk candles for D1, H4, H1 and M15 into its throw-away database (labelled as not broker data) so that there is something to analyse | `pip install playwright && playwright install chromium`, `npm run build`, then `python3 terminal/scripts/smoke_dashboard.py <screenshot folder>` | 63 of 63 |
| the setup launcher `terminal/gold.py` (for the Windows laptop and the Mac, see `SETUP.md`): what it accepts and refuses, what it writes, that no secret is printed or put in a command line, that it refuses an account that is not a demo | `cd terminal/backend && python3 -m pytest tests/test_launcher.py` | 47 pass (including `gold.py macro`: the FRED key typed hidden, kept only in the private settings file, never printed or put in a command line) |
| the same launcher with real processes: `gold.py bridge` against the MT5 test double, then `gold.py terminal` making a private Python environment, installing the backend, serving the dashboard with market data flowing, a second run reusing the saved settings, Ctrl+C shutdown | `python3 terminal/scripts/smoke_launcher.py` | 29 of 29. **Not covered: the Windows firewall command, the real MetaTrader5 package and a real broker; those run first on your laptop** |
| the recorded analysis replies the dashboard tests use match what the backend code produces now | `python3 terminal/scripts/record_analysis_fixtures.py --check` | up to date |
| 106 deliberate breakages of the macro code (a threshold moved, a stale series allowed to vote, a window edge off by one, a time zone ignored, a calendar row accepted that should be refused, a key shown in a printout of the settings), plus 13 files that read the database, the safety kernel, the clock or the network from the wrong place, or that the agent, the analysis or the market data should not be able to import | `python3 terminal/scripts/mutation_check_macro.py` (four `--shard=I/4` parts) | the tests caught all 93 breakages and all 13 files (run 2026-12-13) |
| the recorded macro replies the dashboard tests use match what the backend code produces now. They are made from **synthetic**, hand-written providers, not from FRED | `python3 terminal/scripts/record_macro_fixtures.py --check` | up to date |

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

The dashboard tests cover: every reply parser (real recorded replies parse; a reply of the wrong
shape is an error and is never shown with a default); the HTTP layer (refusals, denials, an
unreachable backend, the token header sent only when there is a token); the WebSocket client
(resume from the last sequence number, duplicates, back-off, a silent link, a cursor reset, malformed
messages); the pollers (old data cleared after an error, no overlapping calls, paused in a hidden
tab); each page against the pretend backend (price and its freshness, "No live price", the kill
switch, token gating, the live modes that cannot be selected, fetching history, switching
timeframe, log filters, pause and resume); and guards on the dashboard's own source (it cannot arm
live trading, never writes to browser storage, does not import the test doubles, and asks only for
endpoints the backend declares). **The pretend backend, and a stand-in for the chart because jsdom
has no canvas, are test doubles that live only in `frontend/tests/`.** The tests show that the pages
behave correctly for the replies the backend is documented to send. Whether the real chart looks
right is covered only by the real-browser run and by looking at screenshots.

Stage 5 adds 358 backend tests. Every indicator is checked against values worked out by hand
(ADX against a plain re-implementation in exact fractions, Bollinger against numpy, RSI and ATR
against the legacy scripts). The structure rules (swings, breaks, order blocks, fair value gaps,
sweeps, equal levels, premium and discount, previous day and week levels) are checked on small
price paths drawn in the tests, with mirrored and rescaled paths required to give mirrored and
unchanged answers. The look-ahead tests overwrite every bar after a chosen bar with garbage and
require identical output at and before it, compare a prefix of a series with the full series, and
fail on deliberately leaky versions of the code. Further tests cover the multi-timeframe votes,
weights, conflicts and setup, both endpoints (including missing and invalid candles), the
`GT_MTF_WEIGHTS` setting, and the rule that the package imports nothing from the rest of the
terminal. **None of these tests uses real broker candles.** The price paths are written in the
tests, so they show that the code follows its written definitions (`docs/indicators.md`), not that
those definitions match how you read your chart.

Stage 6 adds 239 backend tests (231 for the macro package and its API, 8 for the launcher's macro command). The bias rules are checked on small made-up
data sets with every threshold tested on both sides of its boundary; the news restriction on every state and
every window edge; the calendar reader on every kind of bad row (no time zone, bad impact, repeated release,
a file that is too big, a stale file, a file that changes while the backend runs); the FRED adapter on replies
written by hand from FRED's documentation (a good reply, missing values, each error code, a timeout, a wrong
key, and that the key never appears in any message). Further tests check that nothing is stored, that a failed
refresh shows "unavailable" and never the previous numbers, the four endpoints, the settings and the import
rules between packages. **None of these tests has seen a real FRED reply or a real calendar.** The dashboard
tests add 67 for the Macro page and its parsers; its recorded replies come from the real backend code run on
synthetic providers (`scripts/record_macro_fixtures.py`).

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

The easy way, for the Windows laptop with MetaTrader 5 and a Mac: **[SETUP.md](SETUP.md)**. One launcher,
`gold.py`, starts the bridge on Windows (`python gold.py bridge`) and the backend with the dashboard on the
Mac (`python3 gold.py terminal`). It checks that the account is a demo, keeps the keys in a git-ignored
local folder and never prints them. The manual steps below do the same thing by hand.

```
cd terminal/backend
python3 -m pip install -e ".[dev,ws]"
python3 -m pytest
GT_ADMIN_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')" \
  python3 -m uvicorn goldterm.app:create_app --factory --host 127.0.0.1 --port 8000
```

`http://127.0.0.1:8000/docs` shows the API. The first run creates `goldterm.db` (SQLite) in the
current folder, which is git-ignored.

### The dashboard

```
cd terminal/frontend
npm install                 # once; see the note on Node below
npm run build               # writes terminal/frontend/dist
cd ../backend
GT_FRONTEND_DIR=../frontend/dist GT_ADMIN_TOKEN="<your token>" \
  python3 -m uvicorn goldterm.app:create_app --factory --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. The API and the WebSocket keep their own addresses; everything else
is the dashboard. If a zip of this folder already contains `terminal/frontend/dist`, Node is not
needed: set `GT_FRONTEND_DIR` to it and start the backend.

Node: the tests need Node 22.22.2 or newer (or 24.15 or newer, not 25); building alone also works on
Node 20.19 or newer. The tests were run on Node 22.23.5 with npm 10.9.9.

For development, run `npm run dev` in `terminal/frontend` and open `http://localhost:5173`: it
proxies `/api` and `/ws` to `http://127.0.0.1:8000` (set `GT_BACKEND` to change that).
`npm run gen:api` regenerates the API types from the backend after an endpoint changes.

The admin token is typed into **Settings** and is kept in the page's memory only. Reloading the
page forgets it. Engaging the kill switch needs no token; releasing it does.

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
| `GT_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000` | browser origins allowed on the WebSocket (the dev server, and the backend serving the dashboard) |
| `GT_FRONTEND_DIR` | none | a built dashboard folder (it must contain `index.html`). When set, the backend serves it at `/`. The API and the WebSocket win over it, and an unknown `/api/...` address is a 404, not the dashboard |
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
| `GT_MTF_WEIGHTS` | empty, which means `D1:0.30,H4:0.25,H1:0.20,M15:0.15,M5:0.10` | how much each timeframe counts in the multi-timeframe report. Only the ratio matters, and a timeframe you leave out does not count |
| `GT_MACRO_PROVIDER` | `none` | `none` or `fred`. With `none` every macro series says it is unavailable and why |
| `GT_FRED_API_KEY` | none | your own free FRED key (32 lowercase letters and digits). Refused unless the provider is `fred`; never shown in settings, errors, events or logs. `python3 gold.py macro --fred` asks for it hidden and keeps it in the git-ignored local settings |
| `GT_CALENDAR_FILE` | none | path of the economic calendar CSV you supply (format in `docs/macro.md`) |
| `GT_MACRO_REFRESH_SECONDS` | `900` | how long a FRED snapshot is served before it is fetched again (60 to 3600). Nothing is stored between fetches |
| `GT_CALENDAR_MAX_AGE_DAYS` | `7` | the calendar file counts as stale when it was saved longer ago than this (1 to 60) |
| `GT_NEWS_BEFORE_MINUTES`, `GT_NEWS_AFTER_MINUTES` | `30`, `30` | the news restriction window around a release (0 to 720) |
| `GT_NEWS_IMPACTS`, `GT_NEWS_CATEGORIES` | `high`, all | which releases restrict (impact levels, release categories) |
| `GT_NEWS_HORIZON_HOURS` | `24` | how far ahead the calendar must reach for the restriction to say `clear` (1 to 168) |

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
| `GET /api/analysis/{timeframe}?limit=` | no | every indicator, the market structure and the volatility regime as of the close of the newest stored candle (`limit` 1 to 5000, default 500). A value that needs more candles than exist is `null`; no candles gives `insufficient_data`; stored candles that fail validation give a 503 |
| `GET /api/analysis/mtf?limit=` | no | one bias per timeframe, the weighted overall view, conflicts between timeframes, the M15 sweep with its M5 confirmation, previous day and week levels |
| `GET /api/macro/series` | no | twelve FRED series with state, reason, source and recent history (each `unavailable` with a reason when there is no provider or a fetch fails), the topics not provided, the FRED notice when FRED is the source |
| `GET /api/macro/calendar?days_back=&days_ahead=` | no | the releases in your calendar file, the rows it rejected, and the file's state |
| `GET /api/macro/bias` | no | bias for gold, score, votes by family and the data behind each vote; `insufficient_data` when fewer than two families can vote |
| `GET /api/macro/restriction` | no | news restriction: `clear`, `restricted` or `unknown` (calendar missing, stale or unreadable), with the reason |

Send the token as the `X-Admin-Token` header.

## Known limits and what is not verified

* **Docker.** `docker-compose.yml` and `backend/Dockerfile` were written where no Docker daemon
  exists. They have not been built or started.
* **PostgreSQL.** Never exercised. All tests ran on SQLite. `docs/04` notes the one known
  difference (concurrent writers) and its planned fix.
* **No AI yet.** Anything about the agent is design only.
* **The technical analysis has not been run on real candles from your terminal.** Every test uses
  price paths written into the tests. The formulas match their written definitions
  (`docs/indicators.md`); whether they match how you read your chart is for you to compare (see
  "Needed from you").
* **The structure rules are mechanical conventions.** Swings, BOS, CHoCH, order blocks, fair value
  gaps, liquidity sweeps and premium and discount have no single standard definition; other
  platforms and other traders draw them differently. They report what prices did. They do not say
  why, they do not predict, and nothing here is a signal.
* **VWAP uses tick volume** (price changes the broker saw, not traded contracts), restarts each
  UTC day, and is reported only on timeframes of one hour or less. It is an approximation.
* **Previous day and week levels near a broker clock change.** The broker's day is read from each
  daily candle's own open time. For the first trading day after the broker moves its clock, the
  report can read the day one day off within an hour of server midnight (details and a pinning
  test: `docs/indicators.md`, "Known limits"). Not yet seen on real data.
* **The FRED adapter has never run against the real FRED.** It was written from FRED's documentation and
  tested only on replies written by hand (labelled as not recorded). The first real run is yours: see
  `docs/macro.md`, "Checking that it works on your setup".
* **FRED's terms limit what can be built on it.** Its content may not be stored, so nothing from it is written
  to the database or a file: it is held in memory for one refresh interval and shown as "unavailable" if a
  fetch fails. Each user needs their own key. The Macro page must show FRED's notice. FRED also forbids use of
  its API in connection with developing or training AI systems, so the macro package cannot be imported by the
  agent package (a test enforces it); how, or whether, macro results reach the Claude agent is a Stage 7
  decision for you. I am not a lawyer: read the terms yourself.
* **There is no calendar unless you supply one.** Release times, forecasts and impact levels are not built in
  or downloaded, because making them up is not allowed. Without a file the news restriction says `unknown`
  (it will not say `clear`), and the data-surprise vote cannot happen.
* **The bias is a convention, not a forecast.** The thresholds and weights are written rules of thumb about
  how gold has tended to react, not fitted to data and not tested for how well they predict gold. The ICE DXY
  is not available (FRED carries a different dollar index, labelled as such); geopolitics, gold news and
  central-bank demand have no provider and are listed as not provided.
* **numpy is a development dependency only.** It is used by the tests as a cross-check. The
  analysis package itself imports only the standard library.
* **The dashboard shows what Stages 2, 3, 5 and 6 provide.** Eight of its fourteen pages (AI agent,
  Signals, Open positions, Strategy lab, Backtesting, Risk, Journal, Analytics) are
  placeholders that say "Not available" and name the stage that builds them. They request nothing
  from the backend. Performance figures and positions do not exist yet and are not drawn. Entry and exit
  markers and stop-loss and take-profit lines need the execution service (Stage 10) and say so on the
  Live market page.
* **What the chart marks mean is a convention, and old levels are labelled.** The Analysis page and the
  chart's previous day and week lines are only as current as the newest complete daily candle that is
  stored. If that candle is more than 4 days before the analysed candle (a normal weekend is 1 to 3
  days, a long one 4), the page says the levels are out of date and the chart labels the day lines "(N
  days old)". The real-browser run happened to show it: its flat fake M1 and M5 candles are from 2026
  and its synthetic higher timeframes are from 2024, so the Analysis page there reports levels 974
  days old.
* **The dashboard has been checked only in headless Chromium at desktop width (1440 by 900)**,
  against the MT5 test double behind the real bridge. You have not yet opened it on your real
  setup. Other browsers, small screens and sessions left open for many hours are unchecked.
* **MT5 is partly verified on real hardware.** On 2026-12-03 the bridge ran on your laptop against
  `VTMarkets-Demo` and the backend on your Mac: connected, fresh real ticks, the broker clock
  measured as +2 hours. Candle storage from the real terminal, unplugging the network, a market
  close and a daylight-saving change have so far been exercised only against the test double
  behind the bridge (`backend/tests/fakemt5.py`), which returns what the MetaTrader5 documentation
  says it returns.
* **Candles on the chart are closed candles only**, shown in your browser's time zone. History
  fetched before the first live measurement of the broker's clock is drawn hollow, because its
  times assume the clock has not changed (see "Broker time").
* **DNS rebinding.** The backend does not check the `Host` header. While it runs, a hostile web
  page that uses DNS rebinding could in principle make your browser read the unauthenticated
  endpoints (prices, events, safety state) or engage the kill switch, which only stops trading. It
  cannot read the account, change the mode or release the kill switch: those need the admin token.
  A `Host` allowlist is not built. Keep the backend on `127.0.0.1` and do not browse untrusted
  sites while it runs if this matters to you.
* **No Content-Security-Policy or other security headers** are sent with the dashboard. The built
  page loads only its own script and stylesheet: no fonts, scripts or images from other sites. The
  admin token sits in the page's memory, so any script running in the dashboard's own origin could
  read it. None is loaded.
* **TradingView's attribution is a licence condition.** The chart's logo and the notice on the
  Settings page must stay (`../NOTICE.md`). A test fails if the logo is switched off.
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
* **This is not investment advice.** Nothing here has placed an order. Market data has been read
  from one demo account.

## Market data quick start

1. Windows laptop: follow `mt5-bridge/README.md` (check, key, firewall rule, start the bridge).
2. Mac: set `GT_BRIDGE_URL`, `GT_BRIDGE_READ_KEY` and `GT_SYMBOL=XAUUSD-VIP`, start the backend as
   under "Run it" (it needs Python 3.11 or newer), then open
   `http://127.0.0.1:8000/api/market/status`, `/api/market/tick` and `/api/health`.
3. After about 15 seconds the first ticks have confirmed the broker's clock and candles start to
   appear in `/api/market/candles?timeframe=M1`.
4. Open the dashboard at `http://127.0.0.1:8000/` (set `GT_FRONTEND_DIR` as under "The dashboard").

## Technical analysis quick start

With the bridge running and candles stored (see "Market data quick start"), open these on the Mac:

* `http://127.0.0.1:8000/api/analysis/H1`: every indicator, the market structure and the
  volatility regime as of the close of the newest stored H1 candle. Any value that needs more
  candles than are stored is `null`.
* `http://127.0.0.1:8000/api/analysis/H1/overlay`: the numbers the chart draws (EMA values per candle,
  swings, breaks, sweeps, equal levels, the dealing range, the previous day and week levels). It is
  read only like the others and answers 503 `invalid_candles` instead of drawing from candles it cannot
  trust.
* `http://127.0.0.1:8000/api/analysis/mtf`: one bias per timeframe (D1, H4, H1, M15, M5), the
  weighted overall view, conflicts between timeframes, the M15 sweep with its M5 confirmation and
  the previous day and week levels.

`?limit=` sets how many of the newest candles to analyse (1 to 5000, default 500). With no stored
candles the single-timeframe answer says `"status": "insufficient_data"`, and the multi-timeframe
report says `insufficient_data` for the bias and lists the missing timeframes in `warnings`.
Nothing is guessed. The formulas are in `docs/indicators.md`.

## Macro data quick start

1. Make a free FRED key (fred.stlouisfed.org, My Account, API Keys). It is yours: do not share it, and never
   paste it into a chat or a message.
2. On the Mac: `python3 gold.py macro --fred` (the key is typed hidden and kept only in `terminal/.gold`).
3. If you have a calendar CSV (format and a labelled example in `docs/macro.md`):
   `python3 gold.py macro --calendar-file PATH`. Without one, the news restriction says `unknown`.
4. Restart `python3 gold.py terminal`, open the dashboard's Macro page, or `/api/macro/series`,
   `/api/macro/bias` and `/api/macro/restriction`.

## Needed from you (details in `docs/05-roadmap.md`)

1. **Now (Stage 4):** with the bridge running on the laptop, start the backend on the Mac with
   `GT_FRONTEND_DIR` set and open `http://127.0.0.1:8000/`. Look at Overview, Live market, System
   logs and Settings, and tell me what is wrong, confusing or missing (a screenshot of each helps).
   Press **Engage kill switch** once, then release it in Settings with your admin token, to see it
   work. Also tell me whether the chart shows real candles with the right times in your zone.
2. **Stage 5, once the backend has stored real candles:** on the dashboard's Live market page tick the
   six boxes under "Analysis on the chart", open the Analysis page, and open `/api/analysis/H1` and
   `/api/analysis/mtf` and compare a few numbers with your own chart (RSI, an EMA, the last swing
   high and low, the M15 sweep). Tell me which ones do not match what you see.
3. **Stage 6:** make your own free FRED key and run the first real macro check (`docs/macro.md`, "Checking that
   it works on your setup"). Tell me what each series on the Macro page says, and compare two or three
   numbers with the FRED website. If you have a calendar CSV, load it too. Never send me the key. Also: how
   (or whether) macro results may reach the Claude agent, given FRED's terms (Stage 7).
4. An Anthropic API key and the model to use (Stage 7).
5. Your risk numbers: risk per trade, daily and weekly loss, drawdown, open positions (Stage 9).
6. Whether PostgreSQL in Docker is acceptable on your Mac, or SQLite is enough for now.
