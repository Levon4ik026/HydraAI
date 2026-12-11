import asyncio
from datetime import datetime, timezone
from decimal import Decimal

import pytest
import demo_execution_worker as worker
from hydra_demo.risk_control import RiskConfig


CANDIDATE_ID, (_, EXPIRY) = next(
    (candidate_id, row) for candidate_id, row in worker.contract().items() if row[0] == "PUT"
)


class FakeBroker:
    def __init__(self, profit="92"):
        self.profit = profit
        self.calls = 0
        self._demo_balance = Decimal("10000")
        self._balance_at = datetime.now(timezone.utc)
        self.on_deal_opened = None

    async def get_market_snapshot(self):
        return {
            "status": "ACTIVE",
            "symbol": "EURUSD",
            "active": True,
            "is_otc": False,
            "positions_verified": True,
            "open_positions": 0,
            "quote_price": 1.09342,
            "quote_age_seconds": 0.1,
            "payout_percent": 92,
            "payout_ratio": 0.92,
            "timeframes_seconds": [EXPIRY * 60],
            "metadata_age_seconds": 1,
        }

    async def open_and_wait(self, *args, **kwargs):
        self.calls += 1

        if self.on_deal_opened:
            self.on_deal_opened({
                "deal_id": "TEST-DEAL",
                "mode": "DEMO",
                "amount": 100,
                "open_price": "1.09342",
            })

        return {
            "deal_id": "TEST-DEAL",
            "profit": self.profit,
            "open_price": "1.09342",
            "close_price": "1.09320",
            "open_timestamp": datetime.now(
                timezone.utc
            ).timestamp(),
        }


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setattr(
        worker, "STATE_PATH",
        tmp_path / "execution_state.json"
    )
    monkeypatch.setattr(worker, "STAKE", 100)
    monkeypatch.setattr(worker, "RISK_CONFIG", RiskConfig())

    # Timing is tested separately from order execution.
    monkeypatch.setattr(
        worker, "signal_rejection",
        lambda *args: None
    )

    monkeypatch.setattr(worker, "ready_session", lambda: "test-ready")
    state = worker.load_state()
    now = datetime.now(timezone.utc).isoformat()

    command = {
        "candidate_id": CANDIDATE_ID,
        "feed_session": "test-ready",
        "direction": "PUT",
        "expiry_minutes": EXPIRY,
        "signal_time": now,
        "entry_time": now,
        "entry_price": 1.09342,
    }

    return state, command


def execute(broker, command, state):
    asyncio.run(
        worker.handle_signal(broker, command, state)
    )


def test_confirmed_win(context):
    state, command = context
    broker = FakeBroker("92")

    execute(broker, command, state)

    assert broker.calls == 1
    assert Decimal(state["risk_daily_net"]) == 92
    assert state["risk_loss_streak"] == 0
    assert list(state["signals"].values())[0]["status"] == "CLOSED"


def test_confirmed_loss(context):
    state, command = context
    broker = FakeBroker("-100")

    execute(broker, command, state)

    assert broker.calls == 1
    assert Decimal(state["risk_daily_net"]) == -100
    assert state["risk_loss_streak"] == 1


def test_duplicate_order_blocked(context):
    state, command = context
    broker = FakeBroker()

    execute(broker, command, state)
    execute(broker, command, state)

    assert broker.calls == 1


def test_insufficient_balance(context):
    state, command = context
    broker = FakeBroker()
    broker._demo_balance = Decimal("50")

    execute(broker, command, state)

    assert broker.calls == 0


def test_unconfirmed_balance(context):
    state, command = context
    broker = FakeBroker()
    broker._demo_balance = None

    execute(broker, command, state)

    assert broker.calls == 0


def test_invalid_strategy_direction(context):
    state, command = context
    broker = FakeBroker()
    command["direction"] = "CALL"

    execute(broker, command, state)

    assert broker.calls == 0


def test_persistent_risk_stop(context):
    state, command = context
    broker = FakeBroker()
    state["risk_stop_reason"] = "LOSS_STREAK_LIMIT"

    execute(broker, command, state)

    assert broker.calls == 0


def test_uncertain_order_blocks_trading(context):
    state, command = context

    class BrokenBroker(FakeBroker):
        async def open_and_wait(self, *args, **kwargs):
            self.calls += 1
            raise TimeoutError("Simulated broker timeout")

    broker = BrokenBroker()

    execute(broker, command, state)

    assert broker.calls == 1
    assert state["halted"] is True

    restored = worker.load_state()
    assert restored["halted"] is True

    execute(broker, command, restored)

    assert broker.calls == 1


def test_session_change_between_signal_and_submit(context, monkeypatch):
    state, command = context
    broker = FakeBroker()
    sessions = iter(("test-ready", "new-session"))
    monkeypatch.setattr(worker, "ready_session", lambda: next(sessions))
    execute(broker, command, state)
    assert broker.calls == 0
    assert not state["signals"]


def test_unavailable_expiry_never_substituted(context):
    state, command = context

    class RestrictedBroker(FakeBroker):
        async def get_market_snapshot(self):
            return {**await super().get_market_snapshot(), "timeframes_seconds": [60, 120]}

    broker = RestrictedBroker()
    execute(broker, command, state)
    assert broker.calls == 0
    assert not state["signals"]


def test_consecutive_loss_halts_next_signal(context, monkeypatch):
    state, command = context
    monkeypatch.setattr(worker, "RISK_CONFIG", RiskConfig(daily_enabled=False, streak_limit=2))
    broker = FakeBroker("-100")
    for minute in range(3):
        command["signal_time"] = f"2026-11-30T12:0{minute}:00+00:00"
        execute(broker, command, state)
    assert broker.calls == 2
    assert state["risk_stop_reason"] == "LOSS_STREAK_LIMIT"
