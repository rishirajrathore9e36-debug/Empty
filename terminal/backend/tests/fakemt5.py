"""TEST DOUBLE, tests only. A stand-in for the MetaTrader5 Python module.

It returns what the MT5 documentation says the real module returns (named tuples, a numpy
structured array for candles, None on errors, broker SERVER time encoded as if it were UTC) and it
has a controllable clock, tick age and broker time offset, including an offset that changes at a
chosen moment (a daylight-saving jump). Production has no mock mode: nothing outside tests/
imports this file, and a test checks that.

Passing against this proves the code follows the documented contract. It does not prove the code
works against a real terminal: that is verified separately with the user's own MT5 (gt_bridge.py --check).
"""
from __future__ import annotations

import importlib.util
import secrets
import sys
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import numpy as np

from goldterm.marketdata.client import BridgeClient
from goldterm.marketdata.signing import request_message, sign

BRIDGE_PATH = Path(__file__).resolve().parents[2] / "mt5-bridge" / "gt_bridge.py"
BRIDGE_KEY = "test-bridge-key-0123456789abcdefghij"


def load_bridge():
    """The real gt_bridge.py, loaded from its file (it is a standalone script, not a package)."""
    if "gt_bridge" in sys.modules:
        return sys.modules["gt_bridge"]
    spec = importlib.util.spec_from_file_location("gt_bridge", BRIDGE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["gt_bridge"] = module
    spec.loader.exec_module(module)
    return module


class World:
    """One shared clock. Calling it gives epoch seconds (the bridge's clock); .utc() gives a datetime."""

    START = datetime(2026, 12, 2, 8, 0, 0, tzinfo=timezone.utc).timestamp()  # a Wednesday: the market is open

    def __init__(self):
        self.now = self.START

    def __call__(self):
        return self.now

    def utc(self):
        return datetime.fromtimestamp(self.now, timezone.utc)

    def advance(self, seconds):
        self.now += seconds


Tick = namedtuple("Tick", "time bid ask last volume time_msc flags volume_real")
TerminalInfo = namedtuple("TerminalInfo", "connected build company trade_allowed")
AccountInfo = namedtuple("AccountInfo", "login trade_mode leverage balance equity profit margin margin_free "
                                        "margin_level credit trade_allowed server currency name company")
# note: no volume_limit field, to prove a field MT5 does not give comes back as null
SymbolInfo = namedtuple("SymbolInfo", "name description digits point spread spread_float visible trade_mode "
                                      "trade_calc_mode trade_stops_level trade_freeze_level trade_tick_size "
                                      "trade_tick_value trade_tick_value_profit trade_tick_value_loss "
                                      "trade_contract_size volume_min volume_max volume_step swap_long swap_short "
                                      "margin_initial margin_maintenance currency_base currency_profit "
                                      "currency_margin")
Position = namedtuple("Position", "ticket time type volume price_open sl tp price_current swap profit magic symbol")
Order = namedtuple("Order", "ticket time_setup type volume_initial volume_current price_open sl tp magic symbol")
RATE_DTYPE = [("time", "<i8"), ("open", "<f8"), ("high", "<f8"), ("low", "<f8"), ("close", "<f8"),
              ("tick_volume", "<u8"), ("spread", "<i4"), ("real_volume", "<u8")]


class FakeMT5:
    TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15, TIMEFRAME_M30 = 1, 5, 15, 30
    TIMEFRAME_H1, TIMEFRAME_H4, TIMEFRAME_D1 = 16385, 16388, 16408
    ACCOUNT_TRADE_MODE_DEMO, ACCOUNT_TRADE_MODE_CONTEST, ACCOUNT_TRADE_MODE_REAL = 0, 1, 2
    STEPS = {1: 60, 5: 300, 15: 900, 30: 1800, 16385: 3600, 16388: 14400, 16408: 86400}

    def __init__(self, world, symbol="XAUUSD-VIP", offset=7200, auto_advance=0.0):
        self.world = world
        self.symbol = symbol
        self.offsets = [(None, offset)]  # (utc_from, offset seconds); the last entry that has started applies
        self.auto_advance = auto_advance
        self.initialized = True
        self.init_ok = True
        self.connected = True
        self.tick_age = 0.4
        self.bid, self.ask = 3612.88, 3613.15
        self.price_shift = 0.0
        self.tick_available = True
        self.symbol_known = True
        self.account_mode = 0
        self.login = 12345678
        self.positions, self.orders = (), ()
        self.positions_none_ok = False  # None plus last_error code 1 means "no positions" on some terminals
        self.fail_lists = False
        self.rates_mutator = None
        self.last = (1, "Success")
        self.calls = []
        self.init_args = []

    # ---- the broker's clock
    def offset_at_utc(self, utc):
        current = self.offsets[0][1]
        for start, offset in self.offsets:
            if start is None or utc >= start:
                current = offset
        return current

    def set_offset(self, offset, from_utc):
        self.offsets.append((from_utc, offset))

    def server_time(self, utc):
        return utc + self.offset_at_utc(utc)

    def _bar_offset(self, server_time):
        for i, (start, offset) in enumerate(self.offsets):
            end = self.offsets[i + 1][0] if i + 1 < len(self.offsets) else None
            utc = server_time - offset
            if (start is None or utc >= start) and (end is None or utc < end):
                return offset
        return None  # inside the skipped hour of a forward jump

    # ---- MetaTrader5 API
    def initialize(self, *args, **kwargs):
        self.calls.append("initialize")
        self.init_args.append((args, kwargs))
        if self.init_ok:
            self.initialized = True
            return True
        self.last = (-10003, "IPC initialize failed")
        return False

    def shutdown(self):
        self.calls.append("shutdown")

    def last_error(self):
        return self.last

    def terminal_info(self):
        self.calls.append("terminal_info")
        if not self.initialized:
            self.last = (-10004, "No IPC connection")
            return None
        return TerminalInfo(self.connected, 5000, "VT Markets (Pty) Ltd", True)

    def account_info(self):
        self.calls.append("account_info")
        return AccountInfo(self.login, self.account_mode, 500, 10000.0, 10012.5, 12.5, 0.0, 10000.0, 0.0, 0.0,
                           True, "VTMarkets-Demo", "USD", "Test Person", "VT Markets")

    def symbol_info(self, name):
        self.calls.append("symbol_info")
        if not self.symbol_known or name != self.symbol:
            self.last = (-1, "Terminal: Invalid params")
            return None
        return SymbolInfo(name, "Gold vs US Dollar", 2, 0.01, 27, False, True, 4, 0, 0, 0, 0.01, 1.0, 1.0, 1.0,
                          100.0, 0.01, 100.0, 0.01, -25.0, 10.0, 0.0, 0.0, "XAU", "USD", "USD")

    def symbol_select(self, name, enable):
        self.calls.append("symbol_select")
        return True

    def symbol_info_tick(self, name):
        self.calls.append("symbol_info_tick")
        if self.auto_advance:
            self.world.advance(self.auto_advance)
        if not self.tick_available or name != self.symbol:
            self.last = (-1, "no tick")
            return None
        utc = self.world.now - self.tick_age
        seconds = self.server_time(utc)
        return Tick(int(seconds), self.bid, self.ask, 0.0, 0, int(round(seconds * 1000)), 6, 0.0)

    def copy_rates_from_pos(self, name, timeframe, start, count):
        self.calls.append("copy_rates_from_pos")
        step = self.STEPS[timeframe]
        t = int(self.server_time(self.world.now - self.tick_age) // step) * step  # the bar holding the last tick
        rows = []
        for _ in range(count * 3 + 50):
            if len(rows) == count:
                break
            if self._bar_offset(t) is not None:
                base = 3600.0 + (t // step) % 40 + self.price_shift
                rows.append((t, base, base + 2.0, base - 1.0, base + 1.0, 100 + (t // step) % 7, 25, 0))
            t -= step
        rows.reverse()
        if self.rates_mutator:
            rows = self.rates_mutator(rows)
        if not rows:
            self.last = (-1, "no data")
            return None
        return np.array(rows, dtype=RATE_DTYPE)

    def positions_get(self, *args, **kwargs):
        self.calls.append("positions_get")
        if self.fail_lists:
            self.last = (-1, "failed")
            return None
        if self.positions_none_ok and not self.positions:
            self.last = (1, "Success")
            return None
        return tuple(self.positions)

    def orders_get(self, *args, **kwargs):
        self.calls.append("orders_get")
        if self.fail_lists:
            self.last = (-1, "failed")
            return None
        return tuple(self.orders)


class InProcessClient(BridgeClient):
    """The real client logic (signing, reply verification) wired straight to a BridgeApp, no sockets."""

    def __init__(self, app, world, key=BRIDGE_KEY):
        super().__init__("http://127.0.0.1:1", key, clock=world)
        self.app = app
        self.fail = None  # set to an exception to simulate an unreachable bridge
        self.tamper = None  # optional function(status, headers, raw) -> (status, headers, raw)

    def get(self, path, timeout=None, **params):
        if self.fail is not None:
            raise self.fail
        target = path + (("?" + urlencode(sorted((k, str(v)) for k, v in params.items()))) if params else "")
        nonce, ts = secrets.token_hex(16), int(self._clock())
        headers = {"X-GT-Timestamp": str(ts), "X-GT-Nonce": nonce,
                   "X-GT-Signature": sign(self._key, request_message("GET", target, ts, nonce))}
        status, reply_headers, raw = self.app.handle("GET", target, headers, "127.0.0.1")
        if self.tamper:
            status, reply_headers, raw = self.tamper(status, reply_headers, raw)
        return self._interpret(status, reply_headers, raw, nonce)


def feed(service, world, n=3, step=1.0):
    """n distinct ticks, one every `step` seconds. Returns the last tick."""
    tick = None
    for _ in range(n):
        world.advance(step)
        tick = service.fetch_tick()
    return tick
