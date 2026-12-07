"""The multi-timeframe weights setting: good values parse, bad ones stop the server from starting."""
import pytest

from goldterm.analysis.mtf import DEFAULT_WEIGHTS
from goldterm.config import ConfigError, Settings


def env(**extra):
    return Settings.from_env({k: str(v) for k, v in extra.items()})


def test_the_default_is_the_built_in_weights():
    assert Settings().mtf_weights == "" and Settings().mtf_weight_map() == DEFAULT_WEIGHTS
    assert env(GT_MTF_WEIGHTS="   ").mtf_weight_map() == DEFAULT_WEIGHTS
    assert env().mtf_weight_map() == DEFAULT_WEIGHTS


def test_the_default_weights_are_the_ones_in_the_specification():
    assert DEFAULT_WEIGHTS == {"D1": 0.30, "H4": 0.25, "H1": 0.20, "M15": 0.15, "M5": 0.10}
    assert abs(sum(DEFAULT_WEIGHTS.values()) - 1.0) < 1e-12


def test_weights_from_the_environment():
    assert env(GT_MTF_WEIGHTS="d1:2, h1:1").mtf_weight_map() == {"D1": 2.0, "H1": 1.0}
    assert env(GT_MTF_WEIGHTS="D1:0.5,H4:0.5").mtf_weights == "D1:0.5,H4:0.5"


def test_the_returned_map_is_a_copy():
    s = Settings()
    s.mtf_weight_map()["D1"] = 99
    assert s.mtf_weight_map()["D1"] == 0.30 and DEFAULT_WEIGHTS["D1"] == 0.30


@pytest.mark.parametrize("text", ["D1", "D1:", "W1:1", "D1:0", "D1:-1", "D1:abc", "D1:nan", "D1:inf", "D1:1,D1:2", ",,,:"])
def test_bad_weights_stop_the_server_starting(text):
    with pytest.raises(ConfigError) as err:
        env(GT_MTF_WEIGHTS=text)
    assert "GT_MTF_WEIGHTS" in str(err.value)


def test_bad_weights_are_refused_when_settings_are_built_directly_too():
    with pytest.raises(ConfigError):
        Settings(mtf_weights="D1:0")
