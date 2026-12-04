# Notice

## Original work

This repository began as a copy of **day-trader-skill** ("The Trader skill v2: 11 day-trading
skills") by Jake Schincariol, <https://github.com/jakeschincariol/day-trader-skill>, released under
the MIT licence. The copy was taken at commit `3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd`
(2026-10-20).

The original licence and copyright notice are in `LICENSE` and are unchanged
("Copyright (c) 2026 Jake Schincariol"). The MIT licence requires that notice to stay with copies
or substantial portions of the work.

## What was left alone

The eleven `trader-*` skill folders, the plugin manifests and `LICENSE` are unmodified. The new code
loads the eleven scripts only through a loader that checks each file against a recorded SHA-256
(`terminal/backend/goldterm/legacy/pins.json`), and a test fails if any of them changes.

## What was added or changed

| path | change |
| --- | --- |
| `terminal/` | new: a local XAUUSD trading terminal, built in stages on top of the original tools. Includes the audit and architecture documents in `terminal/docs/` |
| `NOTICE.md` | new: this file |
| `.gitignore` | new |
| `README.md` | one short section appended at the end that points to `terminal/` |
| `tests/test_repo.py` | two small edits: one assertion so the root-layout test accepts `NOTICE.md` and `terminal/`, and the walk over the repository's text files now skips `node_modules` (the dashboard's installed packages, which are not part of this repository) |

## Licence of the new code

No separate licence has been chosen for the code under `terminal/`. Until the owner chooses one,
treat it as covered by the repository's MIT `LICENSE`.

## Third-party software used so far

Versions are the ones the tests were run with. Licences are as reported by each package's own
installed metadata on 2026-12-01. This is a record, not legal advice.

| package | version | licence | used for |
| --- | --- | --- | --- |
| FastAPI | 0.165.0 | MIT | web API |
| Starlette | 1.7.0 | BSD-3-Clause | web framework under FastAPI |
| SQLAlchemy | 2.1.9 | MIT | database layer |
| Pydantic | 2.13.5 | MIT | request validation |
| Uvicorn | 0.54.0 | BSD-3-Clause | server |
| websockets | 17.4 | BSD-3-Clause | WebSocket support for the server, and the smoke-test client |
| httpx | 0.29.0 | BSD-3-Clause | test client |
| pytest | 9.1.1 | MIT | tests |

### The dashboard (Stage 4)

Versions and licences are as reported by each package's own installed metadata on 2026-12-04.
These five are inside the JavaScript that the dashboard serves. Their licence texts are copied into
`terminal/frontend/public/THIRD-PARTY-NOTICES.txt`, which the build places next to `index.html`.

| package | version | licence | used for |
| --- | --- | --- | --- |
| lightweight-charts (TradingView) | 5.3.0 | Apache-2.0, with an attribution requirement (below) | the candlestick chart |
| fancy-canvas | 2.1.0 | MIT | canvas helper used by lightweight-charts |
| react | 19.3.1 | MIT | user interface |
| react-dom | 19.3.1 | MIT | user interface |
| scheduler | 0.28.0 | MIT | used by react-dom |

These are used to build and test the dashboard and are not part of the files it serves.

| package | version | licence | used for |
| --- | --- | --- | --- |
| Vite | 8.4.1 | MIT | build and development server |
| @vitejs/plugin-react | 6.3.1 | MIT | React support in Vite |
| Tailwind CSS and @tailwindcss/vite | 4.3.5 | MIT | styling |
| TypeScript | 5.9.3 | Apache-2.0 | type checking |
| Vitest | 5.1.2 | MIT | tests |
| jsdom | 31.0.1 | MIT | browser stand-in for tests |
| @testing-library/react, @testing-library/dom | 16.3.3, 10.4.2 | MIT | component tests |
| openapi-typescript | 7.13.0 | MIT | generates the API types from the backend's OpenAPI document |
| @types/react, @types/react-dom, @types/node | 19.3.3, 19.3.0, 26.6.11 | MIT | type declarations |

`npm install` puts 133 packages in `node_modules` on the Linux machine where the tests ran, counting
those installed indirectly: 111 MIT, 7 Apache-2.0, 4 ISC, 3 MPL-2.0, 2 BSD-3-Clause, 2 BSD-2-Clause,
2 BlueOak-1.0.0, 1 Python-2.0 and 1 MIT OR CC0-1.0. The three MPL-2.0 packages are `lightningcss` and
its two Linux builds, which Tailwind runs at build time; they are used unmodified and none of their
code is in the served files. `terminal/frontend/package-lock.json` lists every package, including the
builds for other operating systems.

**TradingView Lightweight Charts.** Its Apache-2.0 licence comes with a requirement, stated in the
package's own README, to credit TradingView and link to <https://www.tradingview.com/> on the page
that users see. The dashboard does this in two places: the chart carries the library's own
attribution logo (`attributionLogo: true`, which links to TradingView), and the About tile on the
Settings page shows the notice below with the link. A test fails if either is removed.

```
TradingView Lightweight Charts(TM)
Copyright (c) 2025 TradingView, Inc. https://www.tradingview.com/
```

The upstream NOTICE file spells the copyright sign with a Cyrillic letter; it is written "(c)" here.

### On the Windows machine

The MT5 bridge (`terminal/mt5-bridge/gt_bridge.py`) imports the `MetaTrader5` Python package, which
the user installs with `pip` on the Windows machine. It is not copied into this repository. Its own
metadata, read on 2026-12-04 from version 5.0.6231 (MetaQuotes Ltd.), gives the licence as MIT. The
MetaTrader 5 terminal itself is MetaQuotes' software, installed by the user from the broker, and is
not redistributed here.

### Not used yet

Not used yet, and not yet checked: a PostgreSQL driver, the Anthropic SDK, and any macro-data
provider. Each will be added to this section, with its terms read first, before it ships.
