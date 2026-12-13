# 03. Reuse versus rebuild assessment

Basis: documents 01 and 02. The verdicts are driven by what the code does today, not
by what the skill names suggest.

## 1. Ground rules

1. **The eleven `trader-*` folders, `tests/` (except one layout test), the plugin
   manifests and the LICENSE stay byte-for-byte unchanged.** That keeps the MIT
   attribution simple, keeps the 315 tests meaningful and lets the legacy code act as
   a reference implementation.
2. **Legacy code is reached only through one adapter** (`goldterm.legacy`). It loads a
   script by file path and refuses to run it if its SHA-256 differs from the pinned
   value recorded at audit time. A changed legacy file therefore fails a test until it
   is re-audited and re-pinned.
3. **New Gold code lives in `terminal/`.** Where it re-implements a legacy idea, a
   differential test runs both on shared inputs (section 7).
4. "Reuse" means one of three things, and the table says which: **call** the legacy
   function, use it as a **test oracle**, or copy its **design**.

## 2. Requirement by requirement

| requirement | what legacy offers | verdict | how |
| --- | --- | --- | --- |
| Executable XAUUSD prices, candles, symbol spec, account | Yahoo only, delayed, unofficial | **build** | MT5 bridge plus market-data service |
| EMA, RSI, MACD, ATR, Bollinger, Stochastic, ADX, VWAP | Wilder RSI; ATR as a simple mean of true range | **build** | vectorised engine; RSI and ATR checked against legacy |
| Smart Money Concepts (BOS, CHoCH, FVG, order blocks, sweeps, equal highs and lows, premium/discount, previous day and week levels) | none | **build** | pure functions over OHLC |
| Multi-timeframe confluence | none | **build** | with one vote per indicator family |
| Macro intelligence | a `macro` keyword tag in `news.py` | **build** | provider interface; news structure reused |
| Strategies | opening-range breakout only | **build** | ORB by session becomes one of ten strategies |
| Risk limits | `check.py` (equity-shaped) | **rebuild, keep patterns** | independent engine |
| Position sizing | `size.py` (whole shares) | **rebuild** | lots from tick size, tick value, volume step |
| Order execution | `ticket.py` plus Claude plus Alpaca MCP | **build** | server-side execution service on MT5 |
| Alerts | `alerts.py` | **adapt** | FX session clock, tick-based crossing |
| News | `news.py` | **adapt** | gold vocabulary and feeds |
| Backtesting | Time Machine simulator | **build, adapt the core** | event-driven engine; generalised resampling |
| Journal and analytics | JSON logs | **build** | database-backed |
| Agent | SKILL.md plus Claude as orchestrator | **build** | agent inside the backend, tools only |
| Dashboard | none | **build** | React terminal |

## 3. Components that can be reused

| legacy item | how it is reused | status |
| --- | --- | --- |
| whole `trader-*` tree | reference implementation and oracle, loaded through the adapter, pinned by hash | adapter done (Stage 2) |
| `scan.rsi` | oracle: the new RSI must agree with it to 1e-9 on the same closes | oracle wrapper done (Stage 2), parity test in Stage 5 |
| `exit.atr_of` | oracle for the *legacy* ATR meaning only (simple mean of true range). The new ATR is Wilder's and is documented as different | wrapper done (Stage 2) |
| `timemachine.simulate`, `build_pool`, `lean`, `verdict` | oracle and design for the generalised resampler; the honest verdict logic (break-even share `1/(1+R)`) is kept | wrapper done (Stage 2), parity test in Stage 11 |
| `exit.compute` | oracle for decimal rounding semantics (stop floors, target rounds half up, refusal reasons) at tick size 0.01 | Stage 9 |
| `alerts.evaluate` | oracle for rule semantics (once-only, `rearm`, percent move) | Stage 6 or 10 |
| `check.fingerprint` and `ticket.parse_yes` | design only: canonical-hash binding and the strict one-order yes grammar | Stage 9 and 10 |
| real TSLA 5-minute fixtures | realistic data for instrument-agnostic engine tests. Never used to make claims about gold | Stage 11 |
| plain-language rendering style (reasons as lists, "max loss about $X if the stop fills") | design | Stage 9 |

## 4. Components that need modification

These are re-implemented in `terminal/`. Legacy behaviour is the specification, and
each change is listed.

| legacy | what must change | new home | stage |
| --- | --- | --- | --- |
| `entry.evaluate` | long and short; MT5's closed-bar rule instead of Yahoo "settle" logic; Asia, London and New York session opens instead of the NYSE open; levels from market structure | `strategies/triggers` | 8 |
| `exit.compute` | cents become the symbol's tick size; shorts; minimum stop distance from the live spread instead of a flat 0.05 %; Wilder ATR | `risk/levels` | 9 |
| `timemachine` | arbitrary slot count instead of 78; M5 and M15 sessions; spread, slippage and commission inside the replay; longs and shorts; history replay for every strategy; equity and risk metrics | `backtest/` | 11 |
| `alerts` | FX/CFD clock instead of NYSE; MT5 ticks for quotes; crossings detected from tick or M1 high/low since the last check; spread, news and connection alerts | `notifications/alerts` | 6 and 10 |
| `news` | gold vocabulary (Fed, CPI, payrolls, yields, dollar, geopolitics, central-bank buying) and feeds; keep dedupe, state and retention | `macro/news`. **Not built in Stage 6:** no news provider is configured, so geopolitics and gold news appear on the Macro page as "not provided" | 6 |
| `check` | see section 5 | `risk/` | 9 |
| `size` | see section 5 | `risk/sizing` | 9 |

## 5. Components that need development

| component | scope | stage |
| --- | --- | --- |
| Safety kernel | execution modes, kill switch, live arming, order guard, persisted and audited | **2 (done)** |
| Event bus and store | persisted, ordered activity stream; WebSocket | **2 (done)** |
| Database layer | SQLAlchemy models, SQLite for local and tests, PostgreSQL target | **2 (done)** |
| Legacy adapter | pinned, path-based loading and oracles | **2 (done)** |
| MT5 bridge | Windows-side service owning the only MT5 session; signed requests; its own hard limits | 3 |
| Market-data service | freshness validation, server-time normalisation, candles, spread, staleness states | 3 |
| Frontend | fourteen pages, live chart, activity stream, settings; Stage 5 adds the Analysis page and chart marks; Stage 6 adds the Macro page | 4, 5, 6 |
| Indicator and structure engine | all indicators and Smart Money Concepts, documented formulas, tests | 5 |
| Multi-timeframe module | weighted, configurable, conflict reporting | 5 |
| Macro engine | provider interface, calendar, yields, dollar, volatility, event restrictions | 6 (built) |
| Claude agent | tool layer, 14-step controlled workflow, structured proposals, journal of tool calls | 7 |
| Strategy engine | ten independent strategies and comparison | 8 |
| Risk engine | independent, all required limits, profiles, audit | 9 |
| Execution service and paper broker | idempotent ledger, reconciliation, paper venue, manual approval | 10 |
| Backtester | replay, walk-forward, out-of-sample, resampling of trades, costs, metrics | 11 |
| Journal and analytics | decisions, trades, performance cuts | 11 |
| Live execution path | explicit arming, bridge integration tests on a demo account first | 12 |

## 6. Excluded

`trader-analyst` (SEC fundamentals), `trader-pelosi` (Congress filings) and the scanner's
universe scan stay in the repository, unwired. They have no role in a one-instrument
spot-gold workflow, and wiring them in would add data sources that cannot support a gold
decision.

## 7. Differential and golden-master tests

| new component | compared with | on |
| --- | --- | --- |
| RSI | `scan.rsi` | seeded random-walk closes, tolerance 1e-9 |
| resampling simulator (78 slots) | `timemachine.simulate` | the same pool and seed: identical probabilities |
| stop and target rounding at tick 0.01 | `exit.compute` | the cases in `tests/test_exit.py` |
| alert rules | `alerts.evaluate` | once-only, `rearm`, percent-move scenarios |
| risk engine | `check.check` | only the rules that are instrument-independent (reward:risk, stop side, trades per day) |

## 8. Licence and attribution

- `LICENSE` is unchanged. A root `NOTICE.md` names the original project, author and commit
  and lists what was added.
- The MIT conditions require the copyright and permission notice to stay with copies or
  substantial portions. Legacy files are kept whole, so this holds by construction.
- Code written under `terminal/` is offered under the same MIT terms unless you decide
  otherwise. Choosing a licence for your own new code is your decision.
- Third-party components (charting library, MT5 Python package, web framework and
  database libraries) have their own licences and, for at least the charting library,
  an attribution requirement. They are listed and checked in `NOTICE.md` before any
  release. Not yet verified.
