# MT5 bridge (read only)

`gt_bridge.py` runs on the Windows computer that has MetaTrader 5. The Gold Terminal backend
(on your Mac) asks it for ticks, candles, the symbol specification and an account snapshot.

**It cannot trade.** It contains no order code (a test checks this), never asks for or stores your
MT5 login or password (it uses the account your terminal is already logged in with), answers GET
requests only, and only for the symbols you list.

Use a **demo** account.

**The short way:** `python gold.py bridge --allow-ip MAC_ADDRESS` from the `terminal` folder does every step
below for you (key, check, firewall line, start) and refuses an account that is not a demo. See
`../SETUP.md`. The steps below are the same thing done by hand.

## What you need

* Windows, MetaTrader 5 installed and logged in to the demo account, kept open.
* Python 3.12, 3.13 or 3.14 for Windows, and `pip install MetaTrader5` (you have done this).
* The Mac and the laptop on the same Wi-Fi.

## Steps on the Windows laptop

Open **Command Prompt** (not PowerShell) in the folder that holds `gt_bridge.py`.

1. Look at what MT5 returns (nothing is sent to the broker). This does not need a key:

   ```
   python gt_bridge.py --symbols XAUUSD-VIP --check
   ```

   Copy the whole output back to me. It shows the account kind, the symbol specification, a real
   tick, the gap between MT5's clock and your computer's UTC clock, and three M1 candles.

2. Make a secret key (once) and keep it: you will paste the same key on the Mac.

   ```
   python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Find the laptop's address with `ipconfig` (the "IPv4 Address" of the Wi-Fi adapter) and the
   Mac's address by running `ipconfig getifaddr en0` in the Mac's Terminal. Call them
   `LAPTOP_IP` and `MAC_IP`.

4. Allow only the Mac through the Windows firewall. Open Command Prompt **as Administrator**:

   ```
   netsh advfirewall firewall add rule name="GoldTerminalBridge" dir=in action=allow protocol=TCP localport=8765 remoteip=MAC_IP
   ```

5. Start the bridge in a normal Command Prompt (the key lives only in this window):

   ```
   set GT_BRIDGE_READ_KEY=PASTE_THE_KEY_HERE
   python gt_bridge.py --host 0.0.0.0 --port 8765 --symbols XAUUSD-VIP --allow-ip MAC_IP
   ```

   It prints `READ ONLY. Listening on ...`. Leave the window open. `Ctrl+C` stops it.

6. Stop it from sleeping: Settings, System, Power, set "Screen and sleep" to Never while plugged in.

To remove the firewall rule later (Administrator Command Prompt):
`netsh advfirewall firewall delete rule name="GoldTerminalBridge"`.

## Steps on the Mac

Needs Python 3.11 or newer.

```
cd terminal/backend
python3 -m pip install -e ".[dev,ws]"
export GT_BRIDGE_URL=http://LAPTOP_IP:8765
export GT_BRIDGE_READ_KEY=PASTE_THE_SAME_KEY_HERE
export GT_SYMBOL=XAUUSD-VIP
export GT_ADMIN_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
python3 -m uvicorn goldterm.app:create_app --factory --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000/api/market/status` and `http://127.0.0.1:8000/api/market/tick`.

## What it serves

All requests are GET and signed (protocol GTv1: HMAC-SHA256 over method, path and query,
timestamp, a one-time nonce and the body hash; replies are signed too, so a forged reply is
refused by the backend). Clocks must agree within 30 seconds.

| path | returns |
| --- | --- |
| `/v1/health` | bridge and MT5 state, account kind (demo or real), server name, masked login |
| `/v1/symbol?name=` | symbol specification (digits, contract size, volume limits, tick size and value, stops level) |
| `/v1/tick?name=` | the latest tick as MT5 reports it |
| `/v1/candles?name=&timeframe=&count=` | up to 5000 candles: M1, M5, M15, M30, H1, H4, D1 |
| `/v1/account` | balance, equity, margin (the login is masked, the name is never sent) |
| `/v1/positions`, `/v1/orders` | open positions and pending orders for the allowed symbols |

Anything MT5 does not provide comes back as `null`. Times are the broker's server time exactly as
MT5 reports them; the backend works out the offset from UTC and corrects them.

## Limits and honest warnings

* **Not encrypted.** Requests and replies are signed (so they cannot be altered or forged) but
  travel as plain HTTP, so anyone on your Wi-Fi could read prices and your balance. Use a network
  you trust and do not expose port 8765 to the internet.
* **Single threaded on purpose.** The MT5 Python API is not thread safe, so one request is served
  at a time.
* **Windows only.** The MetaTrader5 package exists only for Windows.
* **Tested against a stand-in, not yet against your terminal.** The automated tests use a test
  double that returns what the MT5 documentation says it returns. Step 1 above is the first time
  the code meets the real MT5.
