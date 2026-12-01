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
| `tests/test_repo.py` | one assertion edited so the root-layout test accepts `NOTICE.md` and `terminal/` |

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

Not used yet, and not yet checked: the MetaTrader5 Python package, TradingView Lightweight Charts
(its terms include an attribution requirement), React and the front-end toolchain, a PostgreSQL
driver, and any macro-data provider. Each will be added to this table, with its terms read first,
before it ships.
