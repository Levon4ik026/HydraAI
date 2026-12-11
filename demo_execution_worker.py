from __future__ import annotations
import asyncio, json, math, os, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from hydra_demo.v7_dependencies import load as load_v7_dependencies

load_v7_dependencies()

from hydra_demo.pocket_option_demo import PocketOptionDemoAdapter
from hydra_demo.engine import DemoExecutionGate
from hydra_demo.feed_status import ready_session
from hydra_demo.process_lock import process_lock
from hydra_demo.v7 import contract, market_window_open
from hydra_demo.risk_control import (
    RiskConfig,
    prepare_risk,
    check_risk,
    record_result,
    money,
)

BASE = Path(sys.executable).resolve().parents[1] if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
STATE_PATH = BASE / "observer_data" / "demo_execution_state.json"
STAKE = 1
RISK_CONFIG = RiskConfig()
EXECUTION_OPEN_TIMEOUTS = (6, 10, 20)


def load_risk_config():
    def flag(name):
        value = os.getenv(name, "1")
        if value not in ("0", "1"):
            raise ValueError("Invalid risk flag: " + name)
        return value == "1"

    return RiskConfig(
        daily_enabled=flag("HYDRA_DAILY_LIMIT_ENABLED"),
        daily_limit_units=int(
            os.getenv("HYDRA_DAILY_LIMIT_UNITS", "3")
        ),
        streak_enabled=flag("HYDRA_STREAK_LIMIT_ENABLED"),
        streak_limit=int(
            os.getenv("HYDRA_STREAK_LIMIT", "3")
        ),
    )
MAX_ENTRY_PRICE_DEVIATION = 0.00020  # 2 EURUSD pips; reject stale/misaligned signal feed before order submit.

def emit(status: str, **fields) -> None:
    print("HYDRA_EXECUTION|" + json.dumps({"status": status, **fields}, ensure_ascii=False, separators=(",", ":")), flush=True)

def parse_utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None: raise ValueError("timestamp must include timezone")
    return dt.astimezone(timezone.utc)

def load_state() -> dict:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).date().isoformat()

    if not STATE_PATH.exists():
        return {
            "date_utc": today,
            "daily_loss_units": 0.0,
            "signals": {},
            "halted": False,
        }

    state = json.loads(
        STATE_PATH.read_text(encoding="utf-8")
    )

    if (
        not isinstance(state, dict)
        or not isinstance(state.get("signals"), dict)
    ):
        raise RuntimeError(
            "Execution state is corrupt; trading blocked"
        )

    unresolved = [
        key
        for key, item in state["signals"].items()
        if not isinstance(item, dict)
        or item.get("status") != "CLOSED"
    ]

    if unresolved:
        state["halted"] = True
        state["halt_reason"] = (
            "Unresolved previous order; manual review required"
        )
        state["unresolved_signals"] = unresolved
        save_state(state)
        return state

    if state.get("date_utc") != today and not state.get("halted"):
        state.update({
            "date_utc": today,
            "daily_loss_units": 0.0,
            "signals": {},
            "halted": False,
        })

    return state


def save_state(state: dict) -> None:
    payload = json.dumps(state, ensure_ascii=False, indent=2, allow_nan=False)
    tmp = STATE_PATH.with_suffix(".json.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(STATE_PATH)
    finally:
        if tmp.exists():
            tmp.unlink()

def market_rejection(snapshot: dict, expiry_minutes: int) -> str | None:
    if snapshot.get("status") != "ACTIVE": return f"market status {snapshot.get('status')}: {snapshot.get('reason', '')}"
    if snapshot.get("symbol") != "EURUSD" or snapshot.get("is_otc") is not False: return "asset identity mismatch or OTC is prohibited"
    if snapshot.get("active") is not True: return "EURUSD is inactive"
    payout = snapshot.get("payout_ratio")
    if not isinstance(payout, (int, float)) or not math.isfinite(payout) or payout < 0 or payout > 1: return "live payout is missing or invalid"
    if payout < .92 and os.getenv("HYDRA_DEMO_TEST_MODE") != "1": return "live payout is below 92%; DEMO_TEST_MODE is not enabled"
    if expiry_minutes * 60 not in snapshot.get("timeframes_seconds", []): return f"expiry {expiry_minutes * 60}s is not offered by EURUSD"
    if float(snapshot.get("metadata_age_seconds", 999999)) > 45: return "broker asset metadata is stale"
    if snapshot.get("positions_verified") is not True or not isinstance(snapshot.get("open_positions"), int):
        return "broker open-position snapshot is not verified"
    quote = snapshot.get("quote_price")
    quote_age = snapshot.get("quote_age_seconds")
    if not isinstance(quote, (int, float)) or not math.isfinite(quote) or quote <= 0:
        return "fresh broker EURUSD quote is unavailable"
    if not isinstance(quote_age, (int, float)) or not math.isfinite(quote_age) or quote_age < -2 or quote_age > 5:
        return "broker EURUSD quote is stale"
    if snapshot["open_positions"] != 0:
        return f"one-position limit: broker reports {snapshot['open_positions']} open position(s)"
    return None

def signal_rejection(command: dict, now: datetime) -> str | None:
    try:
        tick_time, entry_time = parse_utc(command["tick_time"]), parse_utc(command["entry_time"])
        signal_time = parse_utc(command["signal_time"])
        if (entry_time != tick_time.replace(second=0, microsecond=0)
                or signal_time != entry_time - timedelta(minutes=1)):
            return "signal and entry are not successive M1 candles"
        if not market_window_open(entry_time, command["expiry_minutes"]):
            return "expiry crosses scheduled market closure"
    except Exception as exc: return f"invalid signal timestamp: {exc}"
    tick_age, entry_age = (now-tick_time).total_seconds(), (now-entry_time).total_seconds()
    if tick_age < -2 or tick_age > 5: return f"live tick is stale ({tick_age:.1f}s)"
    if entry_age < -2 or entry_age > 8: return f"entry window expired ({entry_age:.1f}s)"
    return None

async def handle_signal(adapter: PocketOptionDemoAdapter, command: dict, state: dict) -> None:
    candidate_id, direction = str(command.get("candidate_id", "")), str(command.get("direction", "")).upper()
    expiry = command.get("expiry_minutes")
    if type(expiry) is not int or (direction, expiry) != contract().get(candidate_id):
        emit("REJECTED", reason="candidate direction/expiry does not match the approved strategy contract"); return
    reason = signal_rejection(command, datetime.now(timezone.utc))
    if reason: emit("REJECTED", candidate_id=candidate_id, reason=reason); return
    session = ready_session()
    if not session or session != command.get("feed_session"):
        emit("REJECTED", candidate_id=candidate_id, reason="collector recovering or session changed")
        return
    snapshot = await adapter.get_market_snapshot()
    reason = market_rejection(snapshot, expiry)
    if reason: emit("REJECTED", candidate_id=candidate_id, reason=reason, market=snapshot); return
    if state.get("halted"): emit("HALTED", reason="manual review required"); return
    risk_reason = check_risk(state, RISK_CONFIG, STAKE)
    save_state(state)
    if risk_reason:
        emit("RISK_STOP", reason=risk_reason)
        return
    signal_key = "V7|" + parse_utc(command["signal_time"]).isoformat()
    if signal_key in state["signals"]: emit("DUPLICATE_BLOCKED", candidate_id=candidate_id, signal_key=signal_key); return
    entry_price = command.get("entry_price")
    if isinstance(entry_price, bool) or not isinstance(entry_price, (int, float)) or not math.isfinite(entry_price) or entry_price <= 0:
        emit("REJECTED", candidate_id=candidate_id, reason="signal entry price is missing or invalid"); return
    broker_quote = float(snapshot["quote_price"])
    price_deviation = abs(float(entry_price) - broker_quote)
    if price_deviation > MAX_ENTRY_PRICE_DEVIATION:
        emit("REJECTED", candidate_id=candidate_id, reason="signal price differs from fresh broker quote by more than 2 pips",
             signal_entry_price=float(entry_price), broker_quote=broker_quote, deviation=price_deviation); return
    gate = DemoExecutionGate(account_mode="DEMO", instrument="EURUSD", otc=False, explicit_live_authorization=False)
    ok, gate_reason = gate.can_submit(feed_ok=True, payout=float(snapshot["payout_ratio"]),
                                     open_positions=int(snapshot["open_positions"]),
                                     daily_loss_units=0.0,
                                     max_daily_loss_units=float("inf"),
                                     allow_low_payout=os.getenv("HYDRA_DEMO_TEST_MODE") == "1")
    if not ok: emit("REJECTED", candidate_id=candidate_id, reason=gate_reason); return
    balance = adapter._demo_balance
    balance_at = adapter._balance_at

    if balance is None or balance_at is None:
        emit(
            "REJECTED",
            candidate_id=candidate_id,
            reason="DEMO balance not confirmed",
        )
        return

    balance_age = (
        datetime.now(timezone.utc) - balance_at
    ).total_seconds()

    if not 0 <= balance_age <= 30:
        emit(
            "REJECTED",
            candidate_id=candidate_id,
            reason="DEMO balance is stale",
        )
        return

    if not balance.is_finite() or balance < STAKE:
        emit(
            "REJECTED",
            candidate_id=candidate_id,
            reason="Insufficient DEMO balance",
            balance=str(balance),
            stake=STAKE,
        )
        return

    if ready_session() != session or signal_rejection(command, datetime.now(timezone.utc)):
        emit("REJECTED", candidate_id=candidate_id, reason="feed or entry window changed before submission")
        return
    state["signals"][signal_key] = {"status":"SUBMITTING","candidate_id":candidate_id,
        "direction":direction,"entry_time":command["entry_time"],"created_at_utc":datetime.now(timezone.utc).isoformat()}
    save_state(state)
    emit("SUBMITTING", candidate_id=candidate_id, direction=direction, expiry_minutes=expiry,
         payout_percent=snapshot["payout_percent"], stake=STAKE)
    def on_deal_opened(details):
        state["signals"][signal_key].update({
            "status": "OPENED",
            **details,
        })
        save_state(state)

        emit(
            "OPENED",
            candidate_id=candidate_id,
            **details,
        )

    adapter.on_deal_opened = on_deal_opened

    try:
        result = await adapter.open_and_wait(direction, expiry, payout=None, expected_price=entry_price)
        profit = float(result["profit"])
        if not math.isfinite(profit): raise RuntimeError("broker returned non-finite profit")
        net_units = float(snapshot["payout_ratio"]) if profit > 0 else (-1.0 if profit < 0 else 0.0)
        if net_units < 0: state["daily_loss_units"] = float(state.get("daily_loss_units", 0.0)) + abs(net_units)
        elif net_units > 0: state["daily_loss_units"] = max(0.0, float(state.get("daily_loss_units", 0.0)) - net_units)
        risk_reason = record_result(
            state, RISK_CONFIG, STAKE, result["profit"]
        )
        broker_open_price = float(result.get("open_price", 0))
        actual_open_deviation = abs(broker_open_price - float(entry_price)) if broker_open_price > 0 else float("inf")
        state["signals"][signal_key] = {"status":"CLOSED","candidate_id":candidate_id,"direction":direction,
            "deal_id":result["deal_id"],"profit":result["profit"],"net_units":net_units,
            "signal_entry_price":entry_price,"broker_quote_before_order":broker_quote,
            "broker_open_price":result.get("open_price"),"entry_quote_deviation":price_deviation,
            "actual_open_deviation":actual_open_deviation,"broker_close_price":result.get("close_price"),
            "closed_at_utc":datetime.now(timezone.utc).isoformat(),
            "payout_percent":snapshot.get("payout_percent"),
            "demo_test_mode":os.getenv("HYDRA_DEMO_TEST_MODE") == "1"}
        if actual_open_deviation > MAX_ENTRY_PRICE_DEVIATION:
            state["halted"] = True
            state["halt_reason"] = "broker actual open price deviated from signal by more than 2 pips; manual review required"
        save_state(state)
        emit("CLOSED", candidate_id=candidate_id, deal_id=result["deal_id"], direction=direction,
             amount=STAKE,
             open_price=result.get("open_price"),
             close_price=result.get("close_price"),
             open_timestamp=result.get("open_timestamp"),
             profit=result["profit"], net_units=net_units, daily_loss_units=state["daily_loss_units"],
             broker_open_price=broker_open_price, actual_open_deviation=actual_open_deviation,
             payout_percent=snapshot.get("payout_percent"),
             demo_test_mode=os.getenv("HYDRA_DEMO_TEST_MODE") == "1")
        if state.get("halted"):
            emit("HALTED", reason=state["halt_reason"])
        emit(
            "RISK_STATUS",
            daily_net=state["risk_daily_net"],
            loss_streak=state["risk_loss_streak"],
            stop_reason=state["risk_stop_reason"],
        )
        if risk_reason:
            emit("RISK_STOP", reason=risk_reason)
    except Exception as exc:
        state["signals"][signal_key]["status"] = "UNRESOLVED"
        state["signals"][signal_key]["error"] = str(exc)
        state["halted"] = True
        save_state(state)
        emit("HALTED", candidate_id=candidate_id, reason="order outcome uncertain; no retry; manual broker-history check required", error=str(exc))

    finally:
        adapter.on_deal_opened = None


async def publish_demo_balance(adapter):
    try:
        balance = await adapter.get_demo_balance(timeout=10)
        emit("BALANCE", mode="DEMO", balance=str(balance))
    except Exception as exc:
        emit("BALANCE_UNAVAILABLE", reason=str(exc))


async def maintain_connection(adapter, ordering):
    delay = 1
    attempt = 0
    while True:
        if not adapter.connected and not ordering.locked():
            async with ordering:
                opening_timeout = EXECUTION_OPEN_TIMEOUTS[min(attempt, len(EXECUTION_OPEN_TIMEOUTS) - 1)]
                emit("RECONNECTING", attempt=attempt + 1, opening_timeout=opening_timeout)
                try:
                    await adapter.disconnect()
                    await adapter.connect(opening_timeout=opening_timeout)
                    await publish_demo_balance(adapter)
                    emit("READY", mode="DEMO", symbol="EURUSD", stake=STAKE)
                    delay = 1
                    attempt = 0
                except Exception as exc:
                    emit("RECONNECTING", reason=f"{type(exc).__name__}: {exc}")
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 30)
                    attempt += 1
                    continue
        if adapter.connected:
            try:
                emit("MARKET", market=await adapter.get_market_snapshot())
            except Exception:
                emit("RECONNECTING")
            await publish_demo_balance(adapter)
        await asyncio.sleep(5)


async def main() -> int:
    global STAKE, RISK_CONFIG
    if os.name != "nt": emit("ERROR", reason="Windows only"); return 2
    if os.getenv("HYDRA_DEMO_AUTOTRADE") != "1": emit("ERROR", reason="explicit GUI authorization required"); return 2
    if os.getenv("HYDRA_ACCOUNT_MODE", "DEMO").upper() != "DEMO": emit("ERROR", reason="REAL mode rejected"); return 2
    if os.getenv("HYDRA_DEMO_TEST_MODE") == "1": emit("TEST_MODE", reason="DEMO only: minimum payout filter disabled; actual payout will be logged")
    if os.getenv("HYDRA_INSTRUMENT", "EURUSD").upper() != "EURUSD" or os.getenv("HYDRA_ALLOW_OTC", "0") != "0":
        emit("ERROR", reason="only non-OTC EURUSD is permitted"); return 2
    raw_stake = os.getenv("HYDRA_DEMO_STAKE", "1").strip()
    try:
        configured_stake = int(raw_stake)
    except (TypeError, ValueError):
        emit("ERROR", reason="invalid DEMO stake: expected a whole number from 1 to 10000")
        return 2
    if str(configured_stake) != raw_stake or not 1 <= configured_stake <= 10000:
        emit("ERROR", reason="invalid DEMO stake: expected a whole number from 1 to 10000")
        return 2
    STAKE = configured_stake

    try:
        RISK_CONFIG = load_risk_config()
    except (ValueError, TypeError) as exc:
        emit("ERROR", reason="Invalid risk settings: " + str(exc))
        return 2

    emit(
        "RISK_CONFIG",
        daily_enabled=RISK_CONFIG.daily_enabled,
        daily_limit_units=RISK_CONFIG.daily_limit_units,
        streak_enabled=RISK_CONFIG.streak_enabled,
        streak_limit=RISK_CONFIG.streak_limit,
        stake=STAKE,
    )

    contract()
    lock = process_lock(STATE_PATH.with_suffix(".lock"))
    with lock:
        return await run_worker()


async def run_worker():
    state = load_state()
    if state.get("halted"): emit("HALTED", reason="previous unresolved order requires manual review"); return 3
    prepare_risk(state)
    risk_reason = check_risk(state, RISK_CONFIG, STAKE)
    save_state(state)
    if risk_reason:
        emit("RISK_STOP", reason=risk_reason)
        return 3

    adapter = PocketOptionDemoAdapter(amount=STAKE)
    ordering = asyncio.Lock()
    market_task = asyncio.create_task(maintain_connection(adapter, ordering))
    try:
        while True:
            line = await asyncio.to_thread(sys.stdin.readline)
            if not line: break
            try: command = json.loads(line)
            except json.JSONDecodeError: emit("REJECTED", reason="invalid JSON command"); continue
            if not isinstance(command, dict):
                emit("REJECTED", reason="invalid command")
                continue
            if command.get("command") == "STOP":
                emit("STOPPING", reason="no new signals accepted; waiting for current operation"); break
            if state.get("halted"): emit("HALTED", reason="manual review required"); break
            if not adapter.connected or ordering.locked():
                emit("REJECTED", reason="DEMO connection unavailable")
                continue
            async with ordering:
                await handle_signal(adapter, command, state)
            emit("SIGNAL_DONE")
            if state.get("halted"):
                emit("PAUSED", reason="risk halt active; no further trades")
                break
            risk_reason = check_risk(
                state, RISK_CONFIG, STAKE
            )
            save_state(state)
            if risk_reason:
                emit("RISK_STOP", reason=risk_reason)
                break
    except Exception as exc:
        emit("ERROR", reason=f"{type(exc).__name__}: {exc}"); return 4
    finally:
        if market_task is not None:
            market_task.cancel()
            try: await market_task
            except asyncio.CancelledError: pass
            except Exception as exc: emit("ERROR", reason=str(exc))
        try: await adapter.disconnect()
        except Exception: pass
    emit("STOPPED")
    return 0

if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
