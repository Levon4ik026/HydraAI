
import pytest

from hydra_demo.risk_control import (
    RiskConfig,
    prepare_risk,
    check_risk,
    record_result,
    manual_resume,
)


def test_three_losses_stop():
    s = {}
    c = RiskConfig(daily_enabled=False)
    assert record_result(s, c, 100, -100) is None
    assert record_result(s, c, 100, -100) is None
    assert record_result(s, c, 100, -100) == "LOSS_STREAK_LIMIT"


def test_win_resets_streak():
    s = {}
    c = RiskConfig(daily_enabled=False)
    record_result(s, c, 100, -100)
    record_result(s, c, 100, 92)
    assert s["risk_loss_streak"] == 0


def test_draw_preserves_streak():
    s = {}
    c = RiskConfig(daily_enabled=False)
    record_result(s, c, 100, -100)
    record_result(s, c, 100, 0)
    assert s["risk_loss_streak"] == 1


def test_daily_limit():
    s = {}
    c = RiskConfig(streak_enabled=False)
    for _ in range(2):
        assert record_result(s, c, 100, -100) is None
    assert record_result(s, c, 100, -100) == "DAILY_LOSS_LIMIT"


def test_both_limits_disabled():
    s = {}
    c = RiskConfig(
        daily_enabled=False,
        streak_enabled=False,
    )
    for _ in range(10):
        assert record_result(s, c, 100, -100) is None


def test_custom_streak_limit():
    s = {}
    c = RiskConfig(
        daily_enabled=False,
        streak_limit=2,
    )
    record_result(s, c, 100, -100)
    assert record_result(s, c, 100, -100) == "LOSS_STREAK_LIMIT"


def test_new_day_preserves_stop():
    s = {}
    prepare_risk(s, "2026-11-28")
    s["risk_daily_net"] = "-300"
    s["risk_stop_reason"] = "DAILY_LOSS_LIMIT"

    prepare_risk(s, "2026-11-29")

    assert s["risk_daily_net"] == "0"
    assert s["risk_stop_reason"] == "DAILY_LOSS_LIMIT"


def test_manual_resume():
    s = {}
    c = RiskConfig(daily_enabled=False, streak_limit=1)
    record_result(s, c, 100, -100)
    manual_resume(s)
    assert check_risk(s, c, 100) is None


def test_unresolved_order_cannot_resume():
    s = {"halted": True}
    with pytest.raises(RuntimeError):
        manual_resume(s)


def test_manual_resume_preserves_daily_loss():
    s = {}
    c = RiskConfig(daily_limit_units=1)
    record_result(s, c, 100, -100)
    manual_resume(s)
    assert check_risk(s, c, 100) == "DAILY_LOSS_LIMIT"


def test_invalid_limit():
    with pytest.raises(ValueError):
        RiskConfig(streak_limit=0)
