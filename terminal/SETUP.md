# Setup for the two laptops

One launcher, `gold.py`, does the work on both computers. It uses only what Python already includes,
so nothing has to be installed before you run it.

```
  Windows laptop (HP)                              Mac
  MetaTrader 5, VT Markets DEMO                    backend + dashboard (your browser)
  the read-only bridge        ---- same Wi-Fi ---> asks the bridge for prices
  python gold.py bridge                            python3 gold.py terminal
```

Nothing here can place an order. The bridge only reads prices and the demo account; the backend starts
in paper mode and live trading cannot be switched on from this launcher or from the dashboard.

## Before you start (once)

Windows laptop: MetaTrader 5 is open and logged in to the VT Markets demo account, Algo Trading is on,
and XAUUSD-VIP is in the Market Watch list. Python 3.12 or newer is installed (you have 3.14).

Mac: Python 3.11 or newer. Check with `python3 --version`. If it is older, install Python 3.12 from
python.org, or run `brew install python@3.12`. Node.js is not needed: the dashboard is already built.

Copy the project folder to both computers (unzip it anywhere you like; use a folder name without a colon).
Everything below is run from its `terminal` folder.

## First time

1. On the Mac, open Terminal, go to the folder, and ask for the Mac's Wi-Fi address:

   ```
   cd path/to/day-trader-skill/terminal
   python3 gold.py address
   ```

   It prints something like `192.168.1.20`. Keep it for the next step.

2. On the Windows laptop, open Command Prompt, go to the same folder, and start the bridge. If an older
   bridge window is still open from before, close it first.

   ```
   cd /d C:\path\to\day-trader-skill\terminal
   python gold.py bridge --allow-ip 192.168.1.20
   ```

   Use the Mac's address from step 1. The launcher then:
   - makes a long random key and keeps it in the `.gold` folder (it does not show it),
   - asks MetaTrader 5 what it returns, read only, and **stops if the account is not a demo**,
   - opens the Windows firewall for that one port and that one computer. This needs an Administrator
     Command Prompt. If yours is not, it prints the exact line to run in one (Start, type `cmd`, right
     click, Run as administrator). You do this once,
   - starts the bridge and prints the address to give the Mac, like `http://192.168.1.30:8765`.

   Leave this window open. To see the key, open a second Command Prompt in the same folder and run
   `python gold.py key`.

3. On the Mac:

   ```
   python3 gold.py terminal
   ```

   The first time, it makes a private Python environment, installs the backend (about a minute),
   asks for the bridge address from step 2, and asks for the key (type or paste it; it is hidden).
   Then it starts the backend and opens the dashboard in your browser. The Mac must be able to
   reach the laptop on the same Wi-Fi; market data turns "ok" within a few seconds of the bridge connecting.

## Every day after that

Windows: `python gold.py bridge`      Mac: `python3 gold.py terminal`

Both remember their answers. Ctrl+C in a window stops that part. Keep both computers awake and on the
same Wi-Fi while you use it (the launcher asks Windows and macOS not to sleep while it runs; a closed
laptop lid still sleeps).

## Macro data (optional, from Stage 6)

The Macro page reads yields, the dollar, Fed policy and VIX from FRED, and economic releases from a calendar
file you supply. Both are optional; without them the page says "Unavailable" and why. On the Mac:

```
python3 gold.py macro --fred                  # asks for your own free FRED key; typed hidden
python3 gold.py macro --calendar-file PATH    # a CSV economic calendar (format: docs/macro.md)
python3 gold.py macro                         # shows what is set, never the key
```

Make the FRED key for free at fred.stlouisfed.org (My Account, API Keys). It is for you only, and FRED's
terms need each person to use their own: do not share it, and never paste it into a chat or a message. It is
kept only in the `.gold` folder. Restart `python3 gold.py terminal` afterwards. `--no-fred` and
`--no-calendar` switch them off again. The full guide, including the calendar format and how to check the first
real run, is `docs/macro.md`.

## When something is off

| What you see | What it means |
| --- | --- |
| Bridge stops with "not demo" | MT5 is logged in to a real account. Log in to the demo account and run it again. Real accounts are refused on purpose. |
| Bridge: "the check failed" | MT5 is closed, not logged in, or Algo Trading is off. The lines above the message say what MT5 answered. |
| Dashboard says market data is unavailable | The Mac cannot reach the bridge. Check that the Windows window is still open, both are on the same Wi-Fi, and the firewall line was run. |
| It worked yesterday, not today | The Mac's address changed (routers hand out new ones). Run `python3 gold.py address` on the Mac, then `python gold.py bridge --allow-ip NEW_ADDRESS` on Windows. If the laptop's address changed, run `python3 gold.py terminal --bridge-url http://NEW:8765`. |
| "Python 3.11 or newer is needed" (Mac) | Install Python 3.12 as above. |
| Macro page says "Unavailable" | No FRED key yet (`python3 gold.py macro --fred`), or FRED did not answer: the page shows the reason for each series. The news restriction says "unknown" until you supply a calendar file. |
| Dashboard not built | Use the copy of the project that contains `terminal/frontend/dist`, or install Node.js 20.19 or newer and run `python3 gold.py terminal --build`. |

`python3 gold.py status` shows what is set up (including whether FRED is on and a calendar file is set) and never shows a secret. `python3 gold.py token` shows the
admin token, which you type into the dashboard's Settings page to release the kill switch or run a manual
sync. To start over, close everything and delete the `.gold` folder inside `terminal`.

## What it keeps and where

The `.gold` folder inside `terminal` holds the bridge key, the admin token, the FRED key (if you add one), the saved addresses, the
backend's database and the private Python environment. It is excluded from git and its files are readable
only by you. The key and the token are never printed, never put in a command line, and never sent
anywhere except between your two computers. Do not paste either into a chat or a message. The launcher
never asks for, or stores, your broker login or MT5 password.

## What was tested, and what was not

Tested on Linux with real processes: the launcher's `bridge` and `terminal` commands against the MT5 test
double (key creation and permissions, the demo check, market data reaching the backend, the dashboard
being served, a second run reusing the saved settings, secrets absent from output and command lines,
Ctrl+C shutdown). Not testable there: the Windows firewall command, the real MetaTrader5 package and a
real broker. Those run for the first time on your laptop, and the check in step 2 shows what MT5 answers.
