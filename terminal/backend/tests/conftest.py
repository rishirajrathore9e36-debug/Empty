from dataclasses import replace

import pytest

from goldterm.config import Settings
from goldterm.core import build_core
from fakemt5 import BRIDGE_KEY, FakeMT5, InProcessClient, World, load_bridge
from helpers import ADMIN, FakeClock


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def settings(tmp_path):
    return Settings(database_url="sqlite:///%s" % (tmp_path / "test.db"), admin_token=ADMIN,
                    ws_heartbeat_seconds=0.2)


@pytest.fixture
def live_settings(settings):
    """Server started with GT_ALLOW_LIVE=true. Nothing is armed by this alone."""
    return replace(settings, allow_live=True)


@pytest.fixture
def core(settings, clock):
    built = build_core(settings, clock=clock)
    yield built
    built.close()


@pytest.fixture
def live_core(live_settings, clock):
    built = build_core(live_settings, clock=clock)
    yield built
    built.close()


# ---- Stage 3: a stand-in MT5, the real bridge application, and the real client logic, no sockets
@pytest.fixture
def world():
    return World()


@pytest.fixture
def fake(world):
    return FakeMT5(world)


@pytest.fixture
def bridge_app(fake, world):
    return load_bridge().BridgeApp(fake, BRIDGE_KEY.encode(), [fake.symbol], clock=world, monotonic=world,
                                   log=lambda text: None)


@pytest.fixture
def market_client(bridge_app, world):
    return InProcessClient(bridge_app, world)


@pytest.fixture
def market_settings(tmp_path):
    return Settings(database_url="sqlite:///%s/market.db" % tmp_path, admin_token=ADMIN, symbol="XAUUSD-VIP",
                    market_poll_seconds=0, candle_sync_seconds=0, ws_heartbeat_seconds=0.2)


@pytest.fixture
def market_core(market_settings, world, market_client):
    built = build_core(market_settings, clock=world.utc, market_client=market_client)
    yield built
    built.close()
