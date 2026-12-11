import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import demo_execution_worker as worker


@pytest.fixture
def state_path(tmp_path, monkeypatch):
    path = tmp_path / "demo_execution_state.json"
    monkeypatch.setattr(worker, "STATE_PATH", path)
    return path


def write_state(path, status, day=None):
    state = {
        "date_utc": day or datetime.now(
            timezone.utc
        ).date().isoformat(),
        "daily_loss_units": 0.0,
        "signals": {
            "test-signal": {"status": status}
        },
        "halted": False,
    }
    path.write_text(json.dumps(state), encoding="utf-8")


@pytest.mark.parametrize(
    "status",
    ["SUBMITTING", "OPENED", "UNRESOLVED"]
)
def test_unresolved_order_blocks_restart(state_path, status):
    write_state(state_path, status)

    state = worker.load_state()

    assert state["halted"] is True
    assert "test-signal" in state["unresolved_signals"]

    saved = json.loads(
        state_path.read_text(encoding="utf-8")
    )
    assert saved["halted"] is True


@pytest.mark.parametrize(
    "status",
    ["SUBMITTING", "OPENED", "UNRESOLVED"]
)
def test_unresolved_survives_day_change(state_path, status):
    write_state(state_path, status, "2020-01-01")

    state = worker.load_state()

    assert state["halted"] is True
    assert "test-signal" in state["signals"]


def test_closed_order_allows_normal_start(state_path):
    write_state(state_path, "CLOSED")

    state = worker.load_state()

    assert state["halted"] is False


def test_corrupt_state_blocks_start(state_path):
    state_path.write_text("broken json", encoding="utf-8")

    with pytest.raises(ValueError):
        worker.load_state()


def test_invalid_signal_structure_blocks_start(state_path):
    state_path.write_text(
        json.dumps({"signals": []}),
        encoding="utf-8"
    )

    with pytest.raises(RuntimeError):
        worker.load_state()


def test_risk_stop_survives_day_change(state_path):
    write_state(state_path, "CLOSED", "2020-01-01")

    state = json.loads(
        state_path.read_text(encoding="utf-8")
    )
    state["risk_stop_reason"] = "LOSS_STREAK_LIMIT"
    state["risk_loss_streak"] = 3

    state_path.write_text(
        json.dumps(state), encoding="utf-8"
    )

    restored = worker.load_state()

    assert restored["risk_stop_reason"] == "LOSS_STREAK_LIMIT"
    assert restored["risk_loss_streak"] == 3


def test_missing_state_creates_safe_defaults(state_path):
    state = worker.load_state()

    assert state["halted"] is False
    assert state["signals"] == {}
    assert state["daily_loss_units"] == 0.0
