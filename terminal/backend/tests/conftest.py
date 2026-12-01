from dataclasses import replace

import pytest

from goldterm.config import Settings
from goldterm.core import build_core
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
