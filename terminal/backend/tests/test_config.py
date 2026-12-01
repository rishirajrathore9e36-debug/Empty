import pytest

from goldterm.config import ConfigError, Settings
from goldterm.safety.modes import Mode


def test_defaults_are_the_safe_ones():
    s = Settings.from_env({})
    assert s.default_mode is Mode.PAPER
    assert s.allow_live is False
    assert s.allow_real_account is False
    assert s.admin_token is None


def test_environment_overrides_are_parsed():
    s = Settings.from_env({
        "GT_DEFAULT_MODE": "Signal_Only", "GT_ALLOW_LIVE": "TRUE", "GT_ALLOW_REAL_ACCOUNT": "0",
        "GT_ADMIN_TOKEN": "a" * 20, "GT_ARM_TTL_SECONDS": "60", "GT_ARM_CODE_TTL_SECONDS": "30",
        "GT_ARM_MAX_ATTEMPTS": "3", "GT_ALLOWED_ORIGINS": "http://a:1, https://b:2",
        "GT_WS_HEARTBEAT_SECONDS": "1.5", "GT_DATABASE_URL": "sqlite:///x.db",
    })
    assert s.default_mode is Mode.SIGNAL_ONLY
    assert s.allow_live is True and s.allow_real_account is False
    assert s.admin_token == "a" * 20
    assert (s.arm_ttl_seconds, s.arm_code_ttl_seconds, s.arm_max_attempts) == (60, 30, 3)
    assert s.allowed_origins == ("http://a:1", "https://b:2")
    assert s.ws_heartbeat_seconds == 1.5 and s.database_url == "sqlite:///x.db"


@pytest.mark.parametrize("env", [
    {"GT_ALLOW_LIVE": "maybe"},
    {"GT_ALLOW_REAL_ACCOUNT": "2"},
    {"GT_DEFAULT_MODE": "turbo"},
    {"GT_DEFAULT_MODE": "automated_live"},          # live must never be the default
    {"GT_DEFAULT_MODE": "manual_approval"},
    {"GT_ADMIN_TOKEN": "short"},
    {"GT_ARM_TTL_SECONDS": "0"},
    {"GT_ARM_TTL_SECONDS": "soon"},
    {"GT_ARM_CODE_TTL_SECONDS": "1"},
    {"GT_ARM_MAX_ATTEMPTS": "0"},
    {"GT_WS_HEARTBEAT_SECONDS": "0"},
    {"GT_ALLOWED_ORIGINS": "*"},
    {"GT_ALLOWED_ORIGINS": "http://a:1/"},
])
def test_bad_values_stop_the_server_instead_of_being_guessed(env):
    with pytest.raises(ConfigError):
        Settings.from_env(env)


def test_directly_built_settings_are_validated_too():
    with pytest.raises(ConfigError):
        Settings(default_mode=Mode.AUTOMATED_LIVE)


def test_the_admin_token_is_not_in_repr():
    token = "super-secret-token-value-123"
    assert token not in repr(Settings(admin_token=token))
