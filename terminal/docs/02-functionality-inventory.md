# 02. Existing functionality inventory

All eleven skills, what each one really does, what it reads and writes, and what
is hard-coded to US equities. Tags: [code] read in source, [run] executed,
[doc] from SKILL.md or README only. Test counts are the number of test methods. [run]

## 1. trader-scanner (`scan.py`, 36 tests)

**Job.** Find charts that match a rule. It never says "buy". [doc]

- `universe`: downloads Nasdaq Trader's `nasdaqlisted.txt` and `otherlisted.txt`
  and keeps common stock, ordinary shares and ADRs by a staged name filter
  (5,943 symbols on the 2026-10-19 files). [doc]
- `daily`: Yahoo "spark" closes, 20 symbols a request. Setups on daily closes:
  `breakout_20d` (close above the prior 20 closes), `bull_flag` (up over 10 % then
  a 5 % range), `reclaim_ma20`, `oversold` (Wilder RSI 14 under 30),
  `oversold_bounce`. [code: scan.py:516-539]
- `orb`: opening-range breakout on 5-minute bars. Stage 1 uses closes only as a
  necessary condition (`orb_candidate`), stage 2 confirms with real highs and
  lows (`orb_hit`): the first completed bar to close above the range high. A chart
  is `usable` only when every 5-minute slot from 9:30 to the cutoff exists. [code: scan.py:610-644]
- Writes `trader/universe.txt` and `trader/watchlist.json`. [doc]

**US-specific.** NYSE hours and holidays, ticker rules, USD price and volume floors,
Yahoo spark and v8 endpoints, 5-minute grid.
**For Gold.** A one-instrument terminal needs no universe scan. Reusable ideas:
Wilder RSI (standard, verified), "cheap necessary filter, then confirm", opening
range defined by a session open.

## 2. trader-news (`news.py`, 17 tests)

**Job.** Show only new headlines and filings for watched tickers, newest first, with a
tag and the move from yesterday's close. [doc]

- Sources: Yahoo headline RSS per ticker, SEC EDGAR 8-K Atom feed per CIK, Yahoo
  chart for the move (flagged `MOVING` at 3 %: `MOVE_PCT = 3.0`). [code: news.py:55-63]
- Tags from ten regex families: earnings, analyst, legal, deal, capital, people,
  risk, halt, regulatory, macro. 8-K item codes map to plain labels, nine marked
  important. [code: news.py:65-88]
- De-duplication by id, link, or normalised title plus day; seen items kept 30 days;
  item fingerprint is SHA-1 of the id, 16 hex chars. [code: news.py:354-376]
- Needs a SEC contact in `sec_user_agent` or `SEC_USER_AGENT`, else filings are skipped. [doc]

**For Gold.** Keep the structure (fetch, dedupe, state, tag). Replace the vocabulary
(Fed, CPI, payrolls, yields, dollar, geopolitics, central-bank buying) and the feeds.
SEC 8-Ks are irrelevant.

## 3. trader-entry (`entry.py`, 39 tests)

**Job.** Say when a setup has triggered, bar by bar. Long side only. It never places
an order. [code]

- `evaluate(chart, now_utc, setup, or_minutes, interval, level, min_volume_x, cfg)` is a
  pure function returning a status: `waiting`, `triggered`, `expired` or `no-data`,
  with a phase (`closed`, `pre-open`, `forming`, `open`, `after-close`,
  `after-cutoff`). [code: entry.py:408-552]
- Trigger: the first completed bar after the opening range whose **close** is above
  the level (range high, or a price you give). A wick is not a trigger. Optional
  volume multiple against the range's average volume. [code]
- Only closed bars count. A bar is closed when the clock passes its end and Yahoo
  has caught up (`SETTLE = 60` seconds). [code: entry.py:68, 461-471]
- Entry window from config (`no_entries_before` 09:45, `no_entries_after` 15:30);
  on a 1:00 p.m. early close the cutoff moves up by the same 3 hours. [code: entry.py:397-405]
- `watch` runs on a real or simulated clock; writes `trader/entry.json`. [doc]

**For Gold.** Adapt the idea (confirm on a closed bar, one trigger per setup) and rebuild
the details: both directions, MT5's explicit closed-bar semantics, FX sessions.

## 4. trader-exit (`exit.py`, 14 tests)

**Job.** Fix the stop and target before entry. Long side only. [code]

- `compute(...)` works in `Decimal`. Stop rules: `or-mid`, `or-low`, `price:X`,
  `pct:X`, `atr:K`. Stop rounds **down** to the cent (away from entry), target rounds
  half up, target is `R x risk` or a price. [code: exit.py:270-333]
- Refuses: stop at or above entry; stop at or below zero; risk under 0.05 % of the
  price (`MIN_RISK_PCT`, "inside the spread's noise"); target at or below entry. [code: exit.py:58-59, 308-327]
- ATR = simple mean of true range over the last 14 bars (all bars if fewer). Not Wilder. [code: exit.py:469-480]
- Flat-by time 15:55 (12:55 on early closes). Writes `trader/plan.json`. [doc]

**For Gold.** Keep exact-decimal arithmetic and the refusal-with-reason style; swap
cents for the symbol's tick size; add shorts; make the minimum stop distance depend on
the live spread; implement Wilder ATR.

## 5. trader-timemachine (`timemachine.py`, 47 tests)

**Job.** Replay the rest of the session 10,000 times from the stock's own recent bars and
re-run the plan's rule on every past session. [doc]

- Pool: full sessions only (all `SESSION_BARS = 78` five-minute bars), strictly before
  the plan date; each bar becomes four ratios (o, h, l, c over the previous close). [code: timemachine.py:86, 318-342]
- `simulate`: for each bar left in the day, draw a past bar from the same time of day
  plus or minus `window` slots, scale it to the current price, check stop first then
  target, a bar touching both counts as the stop. Deterministic via `random.Random(seed)`
  (default 19). Supports `side` buy or sell. [code: timemachine.py:349-424]
- `history_replay`: re-runs the opening-range rule on each past session; opening-range
  setups only. [code: timemachine.py:451-490]
- Verdict: compares the target's share of replays that hit one side with the break-even
  share `1 / (1 + R)`; thresholds `COIN_FLIP = 0.05`, `STRONG = 0.15`, `MANY_NEITHER = 0.40`. [code: timemachine.py:94-96, 631-676]
- Needs 5-minute bars, at least `MIN_SESSIONS = 20`. [code]

**Measured.** Reproduces the README's TSLA numbers; 10,000 replays take about 1 s. [run]
**For Gold.** The resampling core and the honest verdict logic are worth generalising.
The session model, the history replay and the lack of costs, equity curve and risk
metrics mean the backtesting engine has to be built new. The pool and the history use
the same sessions, so they are not independent evidence of each other.

## 6. trader-risk (`check.py`, 43 tests)

**Job.** PASS or BLOCK every proposed order against the user's limits. [code]

- `check(orders, cfg, portfolio, prices, state, today, now, price_times)` is a pure
  function; `main()` does the file I/O and writes `trader/state/risk.json`. [code: check.py:373, 768]
- Checks: format, asset, short, blocked, size, position cap, cash buffer and margin, stop
  required and on the right side, loss at the stop vs `max_loss_per_trade_usd`, reward:risk,
  daily risk, trades per day, entry window, day-trade guard, duplicates, daily order count. [code]
- Orders are checked in file order **as if each PASS had filled**. [code: check.py:663-683]
- An exit (a sell that only reduces a holding) is never blocked by day limits; those
  become warnings. [code: check.py:658-661]
- Risk is measured from the **higher** of the plan's entry and a fresh price (under 15
  minutes old), so a stale plan cannot understate risk. [code: check.py:487-503]
- Defaults: $50 max loss per trade, $150 daily, 3 trades a day, reward:risk 1.0, stop
  required, window 09:45 to 15:30, paper true, short, options, margin all off. [code: check.py:70-77]

**For Gold.** Rebuild as an independent engine. Keep: pure function, as-if-filled batch
accounting, exits never blocked, fresh-price-raises-risk, reasons as a list.

## 7. trader-budget (`size.py`, 31 tests)

**Job.** Turn a plan into a share count and one bracket order. [code]

- `size_trade` returns the smallest whole-share count that satisfies four limits: max loss
  (`max_loss / risk per share`), position cap, max order, cash after the buffer. Reports
  which limit bound. [code: size.py:366-387]
- Refuses (no order, with a reason) when the size is zero, reward:risk is under the
  minimum, the order is under the minimum, the plan is for another day, the symbol is
  blocked or the plan is a short. A stop too far away is a refusal, never a smaller stop. [code: size.py:319-353, 389-404]
- `bracket_order` emits Alpaca `place_stock_order` fields as strings plus `why` and `plan`
  notes that are never sent. [code: size.py:418-441]
- A weights mode splits a budget across tickers (kept from v1). [doc]

**For Gold.** Rebuild sizing in lots from the symbol's contract size, tick size, tick value
and volume step. Keep "the stop decides the size" and "refuse rather than shrink the stop".

## 8. trader-broker (`ticket.py`, 18 tests)

**Job.** Render each order as a plain ticket, record the user's yes, log results and fills,
build the flatten (close) ticket. It never talks to a broker. [run: no network import]

- Commands: `show`, `approve`, `result`, `fill`, `flatten`, `log`. [doc]
- `status_of` returns READY only for a risk PASS from today for the identical fingerprint,
  not already decided. [code: ticket.py:326-340]
- `apply_fill` keeps cash and per-lot cost basis, selling the oldest lots first. [code: ticket.py:394-439]
- Broker setup instructions: Alpaca's official MCP server in Claude Desktop (paper by
  default, keys in environment variables, order tools on "Needs approval") or the
  Interactive Brokers connector. [doc]

**For Gold.** Rebuild as an execution service on MT5. Keep the per-order explicit approval
idea for manual-approval mode, the flatten flow, and the ledger of every decision.

## 9. trader-alerts (`alerts.py`, 30 tests)

**Job.** Ring once when a price, the clock or the opening bell hits. An alert never trades. [doc]

- `evaluate(rules, quotes, status, state, now_utc)` is pure and returns the rings and the
  new state. Rule types: `above`, `below` (aliases `target`, `stop`), `pct_move`, `time`,
  `opening_bell`. Each rings once; `rearm` re-arms a level when price falls back; time
  rules ring once per trading day; a rule with a `date` is watched that day only. [code: alerts.py:428-492]
- Quotes: Yahoo chart JSON (query2, then query1), Stooq CSV as an alternative; writes
  `trader/prices.json` with each quote's time so risk can reject stale prices. [doc]
- NYSE clock with 2026 and 2027 holidays and early closes, hand-written DST. [code]

**For Gold.** Keep the rule schema, once-only semantics and state handling; replace the
clock with an FX/CFD session clock and the quotes with MT5 ticks; detect level crossings
between checks from tick or M1 high/low history instead of the latest quote only.

## 10. trader-analyst (`facts.py`, 13 tests)

**Job.** Read a company's filed numbers from SEC EDGAR (XBRL company facts, latest 10-Q/10-K
and earnings 8-K) and summarise quarters, margins and growth. Needs a SEC User-Agent. [doc]
Imports `urllib.request`; no sibling imports. [run]
**For Gold.** Excluded. Equity fundamentals have no role in a spot-gold workflow. Stays in
the repository untouched and unwired.

## 11. trader-pelosi (`ptr.py`, 16 tests)

**Job.** Read the House Clerk's Periodic Transaction Report index and PDFs, alert once per new
filing, parse rows (owner, ticker, buy/sell, options, amount range, filing delay). The Senate
is a documented manual route. [doc]
Uses `subprocess` only to call the optional `pdftotext` binary. [run: ptr.py:342]
**For Gold.** Excluded. Congressional equity trades are not a gold signal. Stays unwired.

## Summary table

| skill | pure core worth keeping | network | writes | Gold verdict |
| --- | --- | --- | --- | --- |
| scanner | `rsi`, two-stage filter idea | yes | watchlist | mostly irrelevant |
| news | dedupe, state, tag structure | yes | state | adapt |
| entry | closed-bar trigger idea | yes | entry.json | adapt |
| exit | exact-decimal plan maths | yes | plan.json | adapt |
| timemachine | `simulate`, verdict logic | yes | timemachine.json | adapt the core, build the backtester |
| risk | `check` structure | no | state/risk.json | rebuild, keep patterns |
| budget | "stop decides size" | no | orders.json | rebuild in lots |
| broker | approval and ledger ideas | no | state/broker.json, portfolio.json | rebuild |
| alerts | `evaluate` rule engine | yes | alerts, prices | adapt |
| analyst | none | yes | metrics.json | exclude |
| pelosi | none | yes | state/pelosi.json | exclude |
