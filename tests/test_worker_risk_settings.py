import pytest
import demo_execution_worker as worker

from hydra_demo.risk_control import (
    check_risk,
    record_result,
)


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in (
        "HYDRA_DAILY_LIMIT_ENABLED",
        "HYDRA_DAILY_LIMIT_UNITS",
        "HYDRA_STREAK_LIMIT_ENABLED",
        "HYDRA_STREAK_LIMIT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_default_settings():
    config = worker.load_risk_config()

    assert config.daily_enabled is True
    assert config.daily_limit_units == 3
    assert config.streak_enabled is True
    assert config.streak_limit == 3


def test_custom_settings(monkeypatch):
    monkeypatch.setenv("HYDRA_DAILY_LIMIT_UNITS", "7")
    monkeypatch.setenv("HYDRA_STREAK_LIMIT", "4")

    config = worker.load_risk_config()

    assert config.daily_limit_units == 7
    assert config.streak_limit == 4


def test_daily_limit_only(monkeypatch):
    monkeypatch.setenv("HYDRA_STREAK_LIMIT_ENABLED", "0")

    config = worker.load_risk_config()
    state = {}

    for _ in range(3):
        record_result(state, config, 100, -100)

    assert check_risk(state, config, 100) == "DAILY_LOSS_LIMIT"


def test_streak_limit_only(monkeypatch):
    monkeypatch.setenv("HYDRA_DAILY_LIMIT_ENABLED", "0")

    config = worker.load_risk_config()
    state = {}

    for _ in range(3):
        record_result(state, config, 100, -100)

    assert check_risk(state, config, 100) == "LOSS_STREAK_LIMIT"


def test_both_limits_disabled(monkeypatch):
    monkeypatch.setenv("HYDRA_DAILY_LIMIT_ENABLED", "0")
    monkeypatch.setenv("HYDRA_STREAK_LIMIT_ENABLED", "0")

    config = worker.load_risk_config()
    state = {}

    for _ in range(20):
        record_result(state, config, 100, -100)

    assert check_risk(state, config, 100) is None
    assert state["risk_loss_streak"] == 20
    assert state["risk_daily_net"] == "-2000"


def test_disabled_limits_do_not_clear_existing_stop(monkeypatch):
    monkeypatch.setenv("HYDRA_DAILY_LIMIT_ENABLED", "0")
    monkeypatch.setenv("HYDRA_STREAK_LIMIT_ENABLED", "0")

    config = worker.load_risk_config()

    state = {"risk_stop_reason": "LOSS_STREAK_LIMIT"}

    assert check_risk(state, config, 100) == "LOSS_STREAK_LIMIT"


def test_unresolved_order_always_blocks(monkeypatch):
    monkeypatch.setenv("HYDRA_DAILY_LIMIT_ENABLED", "0")
    monkeypatch.setenv("HYDRA_STREAK_LIMIT_ENABLED", "0")

    config = worker.load_risk_config()

    assert check_risk(
        {"halted": True}, config, 100
    ) == "UNRESOLVED_ORDER"


@pytest.mark.parametrize(
    "name,value",
    [
        ("HYDRA_DAILY_LIMIT_ENABLED", "yes"),
        ("HYDRA_STREAK_LIMIT_ENABLED", "2"),
        ("HYDRA_DAILY_LIMIT_UNITS", "0"),
        ("HYDRA_STREAK_LIMIT", "-1"),
        ("HYDRA_STREAK_LIMIT", "invalid"),
    ],
)
def test_invalid_settings_rejected(monkeypatch, name, value):
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError):
        worker.load_risk_config()
