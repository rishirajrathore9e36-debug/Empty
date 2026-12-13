# Macro intelligence (Stage 6)

What the backend reads about the economy, how it turns that into a "bias for gold" and a "news
restriction", and what it refuses to do. Everything here is read only. Nothing in this stage can place an
order, change a mode or arm anything, and the Risk Engine (Stage 9) will not read it.

## The rules this stage follows

* **Nothing is invented.** A number comes from a data provider or from your calendar file, or it is shown
  as "Unavailable" with the reason. There is no estimate, no default and no value written by an AI.
* **No news is written by an AI.** There is no news provider yet, so geopolitics and gold news are listed
  on the Macro page under "Not provided".
* **Unknown is treated as unsafe.** If the calendar cannot be trusted, the news restriction says
  `unknown`, not `clear`.
* **Stale data does not vote.** A series older than its limit is shown, marked stale, and left out of the
  bias.

## Where the data comes from

| source | what it supplies | what you have to do |
| --- | --- | --- |
| **FRED** (the St. Louis Fed's data service) | yields, real yield, the broad dollar index, VIX, the Fed's target rate, and the monthly and quarterly economic series (below) | make a free key and run `python3 gold.py macro --fred` (the key is typed hidden) |
| **A calendar file you supply** | release times, impact, and the actual, forecast and previous figures of each release | write or export a CSV in the format below and run `python3 gold.py macro --calendar-file PATH` |

Neither is built in. No economic calendar is downloaded and none is bundled: release times and forecasts
are facts that have to be taken from a real source (the official release calendars of the BLS, the BEA and
the Federal Reserve, or a calendar service you trust), and I will not make them up.

### Not provided (and shown as such)

| topic | why |
| --- | --- |
| DXY (the ICE US Dollar Index) | FRED does not carry it. The broad dollar index below is a different, Fed-made index and is labelled as such |
| Geopolitical developments | no news provider is configured |
| Gold-related news | no news provider is configured |
| Central-bank gold demand | no data provider is configured |

## The FRED series

All twelve are read from `https://api.stlouisfed.org/fred/series/observations`.

| id | FRED id | what | how often | stale after (days) | used for |
| --- | --- | --- | --- | --- | --- |
| us2y | DGS2 | US 2-year Treasury yield | daily | 7 | rates vote |
| us10y | DGS10 | US 10-year Treasury yield | daily | 7 | rates vote |
| real10y | DFII10 | US 10-year real yield | daily | 7 | rates vote |
| dollar_broad | DTWEXBGS | broad US dollar index (Federal Reserve, nominal; not the ICE DXY) | daily | 10 | dollar vote |
| fed_target_upper | DFEDTARU | federal funds target rate, upper limit | daily | 10 | policy vote |
| vix | VIXCLS | VIX | daily | 7 | context only, no vote |
| cpi, core_cpi, ppi | CPIAUCSL, CPILFESL, PPIFID | price indexes | monthly | 75 | shown for reference |
| nfp, unemployment | PAYEMS, UNRATE | jobs | monthly | 75 | shown for reference |
| gdp | GDPC1 | real GDP | quarterly | 150 | shown for reference |

The monthly and quarterly series are index levels and are shown for reference. A release only votes when
it is in your calendar file with both an actual and a forecast.

## FRED's terms, and how this code follows them

FRED's terms of use (https://fred.stlouisfed.org/docs/api/terms_of_use.html, read 2026-12-12) put these
conditions on anyone using the API. Each one changed the design:

| the term | what the code does about it |
| --- | --- |
| each user uses their own key | there is no shared key. You make your own, free, and it stays on your computer |
| the notice "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis." must be shown, with a link to the terms | the Macro page shows it, with the link, whenever FRED is the source. A test fails if it is hidden |
| you may not store, cache or archive FRED content, or put it into a database | **nothing from FRED is written to the database or to any file.** The backend keeps one snapshot in memory for one refresh interval (default 15 minutes), fetches again before serving anything older, and if a fetch fails it shows "unavailable", not the previous numbers. Tests and a layering rule enforce that the macro package never opens a file for writing |
| you may not use the API in connection with developing or training AI or machine learning systems | the Claude agent (Stage 7) is **forbidden by a layering test from importing the macro package**, so FRED figures cannot reach it by accident. Whether and how any macro result may be given to the agent is a decision for Stage 7, and I will ask you before it is made. The bias shown here is plain written rules, not AI |

If you read those terms differently from me, or your use is not personal, check them yourself: I am not a
lawyer, and the terms can change.

## Turning it on

On the Mac:

```
python3 gold.py macro --fred                         # asks for your FRED key, typed hidden
python3 gold.py macro --calendar-file ~/gold/calendar.csv
python3 gold.py macro                                # shows what is set (never the key)
python3 gold.py terminal                             # restart for it to take effect
```

`--no-fred` and `--no-calendar` turn them off again; `--no-fred` also forgets the key. The key is kept only
in `terminal/.gold/terminal.settings`, which is git-ignored and readable only by you. It is not printed, not
put in a command line, and never sent anywhere except to FRED. **Do not paste it into a chat or a message.**

Without the launcher, the same things are environment variables:

| setting | default | meaning |
| --- | --- | --- |
| `GT_MACRO_PROVIDER` | `none` | `none` or `fred`. With `none`, every series says "no macro data provider is configured" |
| `GT_FRED_API_KEY` | none | 32 lowercase letters and digits. Refused unless the provider is `fred`. Never shown in settings, errors, events or logs |
| `GT_CALENDAR_FILE` | none | path of the calendar CSV |
| `GT_MACRO_REFRESH_SECONDS` | `900` | how long a snapshot is served before it is fetched again (60 to 3600) |
| `GT_CALENDAR_MAX_AGE_DAYS` | `7` | the calendar file counts as stale when it was last saved longer ago than this (1 to 60) |
| `GT_NEWS_BEFORE_MINUTES`, `GT_NEWS_AFTER_MINUTES` | `30`, `30` | how long before and after a release trading is restricted (0 to 720) |
| `GT_NEWS_IMPACTS` | `high` | which impact levels restrict: any of `high`, `medium`, `low` |
| `GT_NEWS_CATEGORIES` | empty (all) | limit to some of `fed_rate, cpi, core_cpi, ppi, nfp, unemployment, gdp, other` |
| `GT_NEWS_HORIZON_HOURS` | `24` | how far ahead the calendar must reach for a "clear" answer (1 to 168) |

## The calendar file

A CSV with a header row. Columns can be in any order; extra columns are ignored.

| column | needed | meaning |
| --- | --- | --- |
| `release_time_utc` | yes | ISO 8601 **with a zone**: `...Z` for UTC or an offset such as `+05:30`. A time without a zone is refused, not guessed |
| `name` | yes | what is released |
| `impact` | yes | `high`, `medium` or `low` |
| `category` | no | `fed_rate`, `cpi`, `core_cpi`, `ppi`, `nfp`, `unemployment`, `gdp` or `other` (empty means `other`) |
| `actual`, `forecast`, `previous` | no | plain numbers: no `%`, no units. Empty means "not known" |
| `unit` | no | text such as `% m/m` |
| `country` | no | text such as `US` |

The format, with made-up rows (the year 2099 marks them as not real; **do not copy these figures**):

```
release_time_utc,name,category,impact,actual,forecast,previous,unit,country
2099-01-15T13:30:00Z,Example inflation release (format example only),cpi,high,,0.3,0.2,% m/m,US
2099-01-17T19:00:00Z,Example rate decision (format example only),fed_rate,high,,4.5,4.5,%,US
```

Fill `actual` after the release comes out, and save the file: the backend notices the change by itself.

What it checks, and what it does when a row is wrong:

* a row with a bad time, impact, category or number is **rejected, not repaired**; the page lists each
  rejected row with its line number, and while any row is rejected the news restriction says `unknown`
* a repeated release (the same release time and name twice) is rejected
* the file may be at most 2 MB and 20,000 rows
* the file counts as stale when it was last saved more than `GT_CALENDAR_MAX_AGE_DAYS` ago

## How the bias is worked out

One vote per family, so a family with many series cannot drown out one with few. Each family votes
bullish (+1), bearish (-1) or neutral (0), or does not vote.

| family | weight | votes bullish when | votes bearish when |
| --- | --- | --- | --- |
| Interest rates | 0.30 | the real 10-year yield fell by at least 0.10 points over 28 days, or the 10-year and 2-year both fell by at least 0.15 | the same, rising. If the yields disagree, the family does not vote |
| US dollar | 0.25 | the broad dollar index fell by at least 0.5% over 28 days | it rose by at least 0.5% |
| Fed policy | 0.20 | the upper target rate fell by at least 0.10 points over 90 days | it rose by at least 0.10 |
| Data surprises | 0.25 | releases in the last 14 days with an actual and a forecast, netted: weaker inflation, weaker jobs or weaker growth than forecast, or higher unemployment | the reverse |

The score is the weighted mean of the families that voted. At least +0.4 is `bullish`, at most -0.4 is
`bearish`, anything between is `neutral`. **With fewer than two families voting the answer is
`insufficient_data` and there is no score.** A series that is stale or unavailable does not vote, and the
earlier data point must reach back the full period (with up to 7 days of slack for holidays).

Every vote lists the data points behind it, with their dates and sources, and the page says plainly that
these are written rules of thumb about how gold has tended to react: not a forecast and not advice. The
thresholds are conventions, not research results. You can tell me to change them.

## The news restriction

`GET /api/macro/restriction` answers one of three things:

| state | when |
| --- | --- |
| `restricted` | a release of a restricted impact level (default: high) is inside its window, from 30 minutes before to 30 minutes after. This holds even if the calendar is old |
| `unknown` | the calendar is missing, stale, has rejected rows, or does not reach as far ahead as the horizon (default 24 hours). **The system cannot say it is safe, so it says it does not know** |
| `clear` | the calendar is current, fully readable, covers the horizon, and nothing restricted is inside its window |

Stage 9 (the Risk Engine) must treat `unknown` like `restricted`. Nothing reads this answer yet.

## What the backend exposes

All four are read only, need no token, and say "unavailable" with a reason where there is nothing to show.

| endpoint | what it does |
| --- | --- |
| `GET /api/macro/series` | the twelve series with latest value, previous value, change, recent history, state (`ok`, `stale` or `unavailable`), reason, source and fetch time, plus the topics not provided and the FRED notice |
| `GET /api/macro/calendar?days_back=7&days_ahead=14` | releases from the file, rejected rows, the file's state and time (0 to 60 days each way) |
| `GET /api/macro/bias` | bias, score, votes by family, the factors and data behind them, and what could not be read |
| `GET /api/macro/restriction` | `clear`, `restricted` or `unknown`, with the reason, the releases in force and the next release |

Activity log events: `macro.provider_unavailable` and `macro.provider_recovered` (when the provider stops or
resumes answering) and `macro.restriction_changed` (only when the state really changes). The health entry
`macro` says `not_configured`, `ok`, `delayed` (some series missing) or `unavailable`.

## Checking that it works on your setup (the first real run)

The FRED code has been tested only against replies written by hand from FRED's documentation, because
the live service cannot be reached from where it was built. **It has not been run against the real FRED.**

1. Make a free key at fred.stlouisfed.org (My Account, API Keys).
2. `python3 gold.py macro --fred`, type the key (nothing is shown), then `python3 gold.py terminal`.
3. Open `http://127.0.0.1:8000/api/macro/series`. After a few seconds each series should be `ok` with a
   value and a date, or `unavailable` with a reason such as "FRED refused the request (400)" followed by
   FRED's own message, or "FRED did not answer in time".
4. Open the dashboard's Macro page and tell me what you see: which series are `ok`, which are not and the
   reason shown. Compare two or three numbers with the FRED website (the 10-year yield, the dollar index).
   **Do not send me the key, and do not send a screenshot that shows it.**

## Verification

| check | how to re-run | result (2026-12-13) |
| --- | --- | --- |
| backend tests | `cd terminal/backend && python3 -m pytest` | 1,039 pass (the macro part: bias rules, restrictions, calendar file, FRED adapter on hand-written replies, service, wiring, API, settings, import rules, launcher command) |
| 106 deliberate breakages of the macro code (a threshold moved, a stale series allowed to vote, a window edge off by one, a time zone ignored, a key printed, an unsigned or wrong reply accepted, the macro package reading the database, the clock, the network from the wrong file, the agent or analysis importing macro) | `python3 terminal/scripts/mutation_check_macro.py` (four `--shard=I/4` parts) | all caught, none survived |
| dashboard tests | `cd terminal/frontend && npm test` | 340 pass |
| 58 deliberate breakages of the dashboard, 22 of them on the Macro page (the FRED notice hidden, a stale value shown as current, an old number kept after an error, any address turned into a link, a change losing its sign, ...) | `python3 terminal/scripts/mutation_check_frontend.py` | all caught |
| the real backend, the MT5 test double and a real headless Chromium, with a **synthetic** calendar file and no macro provider | `python3 terminal/scripts/smoke_dashboard.py <folder>` | 63 of 63 |
| the replies the dashboard tests use match what the backend produces now | `python3 terminal/scripts/record_macro_fixtures.py --check` | up to date. They are made from **synthetic** providers written in that script, not from FRED |

Not verified: the FRED adapter against the real service, a real calendar file, and the Macro page on your
screen.

## Known limits

* **The FRED adapter is untested against the live service** (above).
* **The calendar is only as good as the file you supply.** If it is wrong, the news restriction is wrong.
  The code only checks that it is readable, current and covers the horizon.
* **Revised data.** FRED's latest value for a monthly series can be revised later. Only the latest
  snapshot is used, and nothing is kept.
* **The broad dollar index is not DXY.** It tracks the dollar against a wider basket of currencies, so
  its moves differ from the DXY quoted on trading platforms.
* **The weights and thresholds are conventions**, not fitted to data and not tested for how well they
  predict gold. The bias is context for a human, not a signal.
* **Holidays.** The 7-day slack for the look-back absorbs normal holidays. A long gap in FRED's data makes
  a family not vote, which is the safe direction.
* **One process.** The snapshot lives in the backend's memory; each backend process fetches its own.
