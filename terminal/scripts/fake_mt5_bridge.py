"""TEST HARNESS ONLY. Runs the real gt_bridge.py against the MT5 TEST DOUBLE on the real clock.

This exists so that scripts/smoke_market.py can exercise the whole wire path (real uvicorn process,
real HTTP, real bridge process) on a machine that has no MetaTrader 5. Everything it serves is
FAKE: the prices are constants, the broker clock is pretended to be UTC+2. It is not a broker and
must never be pointed at by a real deployment.

Usage: python3 fake_mt5_bridge.py --host 127.0.0.1 --port 9999 --symbols XAUUSD-VIP
(the key comes from GT_BRIDGE_READ_KEY, exactly as for the real bridge)
"""
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))  # the test double imports goldterm
sys.path.insert(0, str(ROOT / "backend" / "tests"))

import fakemt5  # noqa: E402  (the test double lives with the tests)


class RealClock:
    """Same interface as fakemt5.World, but it is simply the wall clock."""

    @property
    def now(self):
        return time.time()

    def __call__(self):
        return time.time()


if __name__ == "__main__":
    print("TEST DOUBLE: this bridge serves FAKE MT5 data (constant prices, broker clock pretended UTC+2). "
          "It is not connected to any broker.", file=sys.stderr, flush=True)
    symbol = "XAUUSD-VIP"
    for index, arg in enumerate(sys.argv):
        if arg == "--symbols" and index + 1 < len(sys.argv):
            symbol = sys.argv[index + 1].split(",")[0]
    sys.exit(fakemt5.load_bridge().main(sys.argv[1:], mt5_module=fakemt5.FakeMT5(RealClock(), symbol=symbol, offset=7200)))
