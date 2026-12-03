"""Market data settings: valid ones parse, unsafe or inconsistent ones stop the server from starting."""
import pytest

from goldterm.config import ConfigError, Settings

KEY = "k" * 32
URL = "http://192.168.1.10:8765"


def env(**extra):
    return Settings.from_env({k: str(v) for k, v in extra.items()})


def test_defaults_mean_no_market_data_and_nothing_is_contacted():
    s = Settings()
    assert s.bridge_url is None and s.bridge_key is None and s.symbol == "XAUUSD"
    assert (s.tick_fresh_seconds, s.tick_stale_seconds, s.market_poll_seconds) == (10.0, 60.0, 5.0)
    assert env(GT_SYMBOL="", GT_BRIDGE_URL="", GT_BRIDGE_READ_KEY="").symbol == "XAUUSD"  # empty means unset


def test_a_full_configuration_parses():
    s = env(GT_BRIDGE_URL=URL, GT_BRIDGE_READ_KEY=KEY, GT_SYMBOL="XAUUSD-VIP", GT_TICK_FRESH_SECONDS=5,
            GT_TICK_STALE_SECONDS=30, GT_BRIDGE_TIMEOUT_SECONDS=2, GT_MARKET_POLL_SECONDS=1,
            GT_CANDLE_SYNC_SECONDS=120, GT_CANDLE_TIMEFRAMES="m1, h1,d1", GT_CANDLE_BACKFILL=300)
    assert (s.bridge_url, s.symbol, s.tick_fresh_seconds, s.tick_stale_seconds) == (URL, "XAUUSD-VIP", 5.0, 30.0)
    assert s.candle_timeframes == ("M1", "H1", "D1") and s.candle_backfill == 300 and s.candle_sync_seconds == 120.0


def test_the_key_never_appears_in_a_printout_of_the_settings():
    s = env(GT_BRIDGE_URL=URL, GT_BRIDGE_READ_KEY=KEY)
    assert KEY not in repr(s) and KEY not in str(s)


def test_polling_and_candle_syncing_can_be_switched_off():
    s = env(GT_MARKET_POLL_SECONDS=0, GT_CANDLE_SYNC_SECONDS=0)
    assert s.market_poll_seconds == 0 and s.candle_sync_seconds == 0


@pytest.mark.parametrize("values", [
    dict(GT_BRIDGE_URL=URL),  # a URL without a key
    dict(GT_BRIDGE_READ_KEY=KEY),  # a key without a URL
    dict(GT_BRIDGE_URL=URL, GT_BRIDGE_READ_KEY="short"),
    dict(GT_BRIDGE_URL="192.168.1.10:8765", GT_BRIDGE_READ_KEY=KEY),
    dict(GT_BRIDGE_URL="ftp://192.168.1.10", GT_BRIDGE_READ_KEY=KEY),
    dict(GT_BRIDGE_URL=URL + "/v1", GT_BRIDGE_READ_KEY=KEY),
    dict(GT_BRIDGE_URL="http://user:pw@192.168.1.10:8765", GT_BRIDGE_READ_KEY=KEY),
    dict(GT_SYMBOL="bad symbol"), dict(GT_SYMBOL="A" * 40),
    dict(GT_TICK_FRESH_SECONDS=0), dict(GT_TICK_FRESH_SECONDS=601),
    dict(GT_TICK_FRESH_SECONDS=30, GT_TICK_STALE_SECONDS=30), dict(GT_TICK_STALE_SECONDS=5),
    dict(GT_TICK_STALE_SECONDS=4000), dict(GT_BRIDGE_TIMEOUT_SECONDS=0.1), dict(GT_BRIDGE_TIMEOUT_SECONDS=61),
    dict(GT_MARKET_POLL_SECONDS=0.01), dict(GT_MARKET_POLL_SECONDS=4000), dict(GT_CANDLE_SYNC_SECONDS=0.5),
    dict(GT_CANDLE_TIMEFRAMES="M1,W1"), dict(GT_CANDLE_TIMEFRAMES="M1,m1"), dict(GT_CANDLE_BACKFILL=0),
    dict(GT_CANDLE_BACKFILL=5001), dict(GT_CANDLE_BACKFILL="many"), dict(GT_TICK_FRESH_SECONDS="soon")])
def test_invalid_market_settings_refuse_to_start(values):
    with pytest.raises(ConfigError) as err:
        env(**values)
    assert KEY not in str(err.value)
