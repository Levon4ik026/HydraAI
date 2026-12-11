
from dataclasses import dataclass
from decimal import Decimal
from datetime import datetime, timezone


@dataclass(frozen=True)
class RiskConfig:
    daily_enabled: bool = True
    daily_limit_units: int = 3
    streak_enabled: bool = True
    streak_limit: int = 3

    def __post_init__(self):
        for value in (
            self.daily_limit_units,
            self.streak_limit,
        ):
            if type(value) is not int or not 1 <= value <= 10000:
                raise ValueError("Invalid risk limit")


def money(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Invalid monetary value")
    return result


def utc_day():
    return datetime.now(timezone.utc).date().isoformat()


def prepare_risk(state, day=None):
    day = day or utc_day()

    state.setdefault("risk_date_utc", day)
    state.setdefault("risk_daily_net", "0")
    state.setdefault("risk_loss_streak", 0)
    state.setdefault("risk_stop_reason", None)

    if state["risk_date_utc"] != day:
        state["risk_date_utc"] = day
        state["risk_daily_net"] = "0"

    return state


def check_risk(state, config, stake):
    prepare_risk(state)

    if state.get("halted"):
        return "UNRESOLVED_ORDER"

    if state.get("risk_stop_reason"):
        return state["risk_stop_reason"]

    stake = money(stake)
    if stake <= 0:
        raise ValueError("Invalid stake")

    net = money(state["risk_daily_net"])

    if config.streak_enabled:
        if state["risk_loss_streak"] >= config.streak_limit:
            state["risk_stop_reason"] = "LOSS_STREAK_LIMIT"
            return state["risk_stop_reason"]

    if config.daily_enabled:
        limit = stake * config.daily_limit_units

        if net <= -limit or net - stake < -limit:
            state["risk_stop_reason"] = "DAILY_LOSS_LIMIT"
            return state["risk_stop_reason"]

    return None


def record_result(state, config, stake, net_profit):
    prepare_risk(state)
    profit = money(net_profit)

    state["risk_daily_net"] = str(
        money(state["risk_daily_net"]) + profit
    )

    if profit < 0:
        state["risk_loss_streak"] += 1
    elif profit > 0:
        state["risk_loss_streak"] = 0

    return check_risk(state, config, stake)


def manual_resume(state):
    prepare_risk(state)

    if state.get("halted"):
        raise RuntimeError("Unresolved order requires review")

    state["risk_stop_reason"] = None
    state["risk_loss_streak"] = 0
