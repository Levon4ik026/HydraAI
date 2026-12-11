import sys
import asyncio
import csv
import getpass
import json
import os
import time

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from hydra_demo.v7_dependencies import load as load_v7_dependencies

load_v7_dependencies()

import websockets
from hydra_demo.candle_archive import CandleArchive, record_revisions, repair_timestamp_bom
from hydra_demo.feed_status import publish_feed_status
from hydra_demo.process_lock import process_lock
from hydra_data_quality import completed_window_ready, load_and_check, LIVE_CONTEXT_MINUTES


URL = "wss://try-demo-eu.po.market/socket.io/?EIO=4&transport=websocket"

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent.parent
else:
    BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = BASE_DIR / "observer_data" / "v7_live"
CSV_PATH = DATA_DIR / "eurusd_guest_candles.csv"
LOG_PATH = DATA_DIR / "connection_log.csv"

ASSET = "EURUSD"
PERIOD = 60

PO_TIME_OFFSET_SECONDS = 7200

MAX_TICK_AGE_SECONDS = 180
MAX_FUTURE_SECONDS = 60
MAX_RECONNECT_DELAY = 30
STABLE_SESSION_SECONDS = 60
HISTORY_RETRY_SECONDS = 3
HISTORY_RESPONSE_TIMEOUT = 6
OPEN_TIMEOUTS = (6, 10, 20)



def load_last_saved_minute():
    if not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0:
        return None

    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    if not rows:
        return None

    value = rows[-1]["datetime_utc"]
    result = datetime.fromisoformat(value)

    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)

    return result.replace(second=0, microsecond=0)


def save_candle(writer, file, candle):
    writer.writerow({
        "datetime_utc": candle["minute"].isoformat(),
        "open": str(candle["open"]),
        "high": str(candle["high"]),
        "low": str(candle["low"]),
        "close": str(candle["close"]),
    })

    file.flush()

    print(
        f"CANDLE CLOSED | "
        f"{candle['minute']:%Y-%m-%d %H:%M} UTC | "
        f"O:{candle['open']} H:{candle['high']} "
        f"L:{candle['low']} C:{candle['close']}"
    )


def log_connection_event(event, attempt, details=""):
    new_file = not LOG_PATH.exists() or LOG_PATH.stat().st_size == 0
    with LOG_PATH.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["timestamp_utc", "event", "attempt", "details"])
        w.writerow([datetime.now(timezone.utc).isoformat(), event, attempt, details])


def emit_status(status, details=""):
    message = {
        "status": status,
        "details": str(details),
        "time": datetime.now(timezone.utc).isoformat(),
    }
    publish_feed_status(message)
    print(
        "HYDRA_STATUS|" + json.dumps(message, separators=(",", ":")),
        flush=True
    )


def parse_tick_rows(message):
    try:
        return json.loads(message.decode("utf-8"))
    except Exception as exc:
        print("DIAG PARSE ERROR:", repr(exc))
        return None


def describe_payload_shape(value, path="root", depth=0):
    indent = "  " * depth

    if isinstance(value, dict):
        keys = list(value.keys())
        print(f"{indent}{path}: dict, keys={keys[:20]}")

        if depth >= 4:
            return

        for key, child in list(value.items())[:12]:
            describe_payload_shape(
                child, f"{path}.{key}", depth + 1
            )

    elif isinstance(value, list):
        print(f"{indent}{path}: list, length={len(value)}")

        if depth >= 4:
            return

        for index, child in enumerate(value[:2]):
            describe_payload_shape(
                child, f"{path}[{index}]", depth + 1
            )

    else:
        print(f"{indent}{path}: {type(value).__name__}")


def heartbeat_remaining(heartbeat):
    interval = heartbeat["ping_interval_ms"] + heartbeat["ping_timeout_ms"]
    remaining = heartbeat["last_server_ping"] + interval / 1000 - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Engine.IO server heartbeat missed.")
    return remaining


async def reply_to_ping(ws, heartbeat):
    if heartbeat is not None:
        heartbeat["ping"] += 1
        heartbeat["last_server_ping"] = time.monotonic()
    await ws.send("3")
    if heartbeat is not None:
        heartbeat["pong_sent"] += 1


async def recv_binary_attachment(ws, timeout=10, heartbeat=None):
    deadline = time.monotonic() + timeout

    while True:
        remaining = deadline - time.monotonic()

        if heartbeat is not None:
            remaining = min(remaining, heartbeat_remaining(heartbeat))

        if remaining <= 0:
            raise asyncio.TimeoutError(
                "Socket.IO binary attachment timeout."
            )

        msg = await asyncio.wait_for(
            ws.recv(), timeout=remaining
        )

        if msg == "2":
            await reply_to_ping(ws, heartbeat)
            continue

        if msg == "3":
            if heartbeat is not None:
                heartbeat["pong_received"] += 1
            continue

        if isinstance(msg, bytes):
            return msg

        raise RuntimeError(
            f"Unexpected message while waiting for binary attachment: {msg!r}"
        )




from datetime import datetime, timedelta, timezone
import json

def aggregate_observed_tick(current, tick_time, price):
    """Aggregate observed ticks without inventing OHLC for interrupted minutes.

    First observed minute and first minute following a gap are partial.
    Returns (current, closed_or_none, accepted).
    """
    minute = tick_time.replace(second=0, microsecond=0)
    if current is not None and tick_time < current["last_tick"]:
        return current, None, False
    if current is not None and minute == current["minute"]:
        current["high"] = max(current["high"], price)
        current["low"] = min(current["low"], price)
        current["close"] = price
        current["last_tick"] = tick_time
        return current, None, True
    adjacent = current is not None and (minute - current["minute"]).total_seconds() == 60
    closed = current if adjacent and current["complete"] else None
    return {
        "minute": minute, "open": price, "high": price, "low": price,
        "close": price, "last_tick": tick_time, "complete": adjacent,
    }, closed, True


def emit_live_tick(tick_time, price, candle):
    message = {
        "time": tick_time.isoformat(),
        "price": float(price),
        "minute": candle["minute"].isoformat(),
        "open": float(candle["open"]),
        "high": float(candle["high"]),
        "low": float(candle["low"]),
        "close": float(candle["close"]),
    }
    print("HYDRA_TICK|" + json.dumps(message, separators=(",", ":")), flush=True)


def merge_history_candles(payload, file, writer, state, counters, timestamp_offset=PO_TIME_OFFSET_SECONDS,
                          *, confirmed_history=None):
    if payload.get("asset") != ASSET or payload.get("period") != PERIOD:
        print("HISTORY REJECTED: asset or period mismatch.")
        return

    candles = payload.get("candles")
    if not isinstance(candles, list):
        print("HISTORY REJECTED: candles is not a list.")
        return

    current_minute = datetime.now(timezone.utc).replace(
        second=0, microsecond=0
    )

    def parse_ohlc(o, h, l, c):
        values = [Decimal(str(x)) for x in (o, h, l, c)]

        if not all(x.is_finite() and x > 0 for x in values):
            raise ValueError("Invalid OHLC price.")

        o, h, l, c = values

        if h < max(o, c, l) or l > min(o, c, h):
            raise ValueError("OHLC invariant failed.")

        return {
            "datetime_utc": None,
            "open": str(o),
            "high": str(h),
            "low": str(l),
            "close": str(c),
        }

    # 1. ????????? ???????????? ??????????? ?????.
    file.flush()
    file.seek(0)

    merged = {}
    csv_duplicates = 0
    csv_invalid = 0
    csv_future = 0
    csv_out_of_order = False
    previous_minute = None

    reader = csv.DictReader(file)
    required = {"datetime_utc", "open", "high", "low", "close"}
    if not required.issubset(reader.fieldnames or []):
        print("HISTORY REJECTED: invalid archive header.", flush=True)
        return
    for row in reader:
        try:
            parsed = datetime.fromisoformat(row["datetime_utc"])

            if parsed.tzinfo is None:
                raise ValueError("Timezone missing.")

            minute = parsed.astimezone(timezone.utc)
            if minute.second or minute.microsecond:
                raise ValueError("Existing candle is not aligned to M1.")

            if minute >= current_minute:
                csv_future += 1
                continue

            if previous_minute is not None and minute < previous_minute:
                csv_out_of_order = True
            previous_minute = minute

            values = parse_ohlc(
                row["open"],
                row["high"],
                row["low"],
                row["close"],
            )
            values["datetime_utc"] = minute.isoformat()

            if minute in merged:
                csv_duplicates += 1
                if any(Decimal(merged[minute][field]) != Decimal(values[field])
                       for field in ("open", "high", "low", "close")):
                    csv_invalid += 1
                continue

            merged[minute] = values

        except (
            ValueError, TypeError, KeyError,
            InvalidOperation, OverflowError
        ):
            csv_invalid += 1

    if csv_invalid or csv_future:
        print("HISTORY REJECTED: existing archive contains invalid or unfinished candles.",
              f"invalid={csv_invalid}", f"future={csv_future}", flush=True)
        return

    csv_before = len(merged)

    # 2. ????????? ????????? ?????.
    server_added = 0
    server_replaced = 0
    server_duplicates = 0
    rejected = 0
    server_bars = {}
    conflicting_page = False
    price_fields = ("open", "high", "low", "close")

    for candle in candles:
        try:
            if not isinstance(candle, list) or len(candle) != 5:
                raise ValueError("Invalid candle shape.")

            raw_stamp = Decimal(str(candle[0]))
            if not raw_stamp.is_finite() or raw_stamp != raw_stamp.to_integral_value():
                raise ValueError("Non-integral history timestamp.")
            stamp = int(raw_stamp)

            if stamp <= 0 or stamp % 60 != 0:
                raise ValueError("Invalid candle timestamp.")

            minute = datetime.fromtimestamp(
                stamp - timestamp_offset,
                timezone.utc
            ).replace(second=0, microsecond=0)

            if minute >= current_minute:
                continue

            # ?????? ???????: timestamp, open, close, high, low.
            values = parse_ohlc(
                candle[1],
                candle[3],
                candle[4],
                candle[2],
            )

            if minute in server_bars:
                server_duplicates += 1
                if any(Decimal(server_bars[minute][field]) != Decimal(values[field])
                       for field in price_fields):
                    conflicting_page = True
                    raise ValueError("Conflicting closed server candles in one page")
            server_bars[minute] = values

        except (
            ValueError, TypeError, IndexError,
            InvalidOperation, OverflowError, OSError
        ):
            rejected += 1

    if conflicting_page and confirmed_history is not None:
        raise ValueError("History page contains conflicting closed candles")
    if rejected:
        print("HISTORY REJECTED: invalid incoming candles; archive unchanged.",
              f"rejected={rejected}", flush=True)
        return

    if confirmed_history is not None:
        for minute, bar in server_bars.items():
            previous = confirmed_history.get(minute)
            if previous is not None and any(
                Decimal(previous[field]) != Decimal(bar[field]) for field in price_fields
            ):
                raise ValueError(f"History pages disagree on closed candle {minute.isoformat()}")

    revisions = []
    for minute, values in server_bars.items():
        previous = merged.get(minute)
        if previous is None:
            server_added += 1
            merged[minute] = values
            continue
        changed_fields = [
            field for field in price_fields
            if Decimal(previous[field]) != Decimal(values[field])
        ]
        for field in changed_fields:
            revisions.append({
                "datetime_utc": minute.isoformat(), "field": field,
                "old_value": previous[field], "server_value": values[field],
            })
        if changed_fields and confirmed_history is not None:
            merged[minute] = values
            server_replaced += 1

    # Commit the expected server values first. If the CSV write fails,
    # its old prices still disagree with the journal and block readiness.
    record_revisions(file.name, revisions, server_bars if confirmed_history is not None else None)

    # 3. ????????? ???????????? ????.
    # ?? ?????? ?? ????????? ?????? ????? ??????? ???????? ?????.
    history_ticks = payload.get("history", [])
    valid_ticks = 0
    invalid_ticks = 0
    tick_minutes = set()

    if isinstance(history_ticks, list):
        for tick in history_ticks:
            try:
                if not isinstance(tick, list) or len(tick) < 2:
                    raise ValueError("Invalid tick shape.")

                stamp_value = Decimal(str(tick[0]))
                price = Decimal(str(tick[1]))

                if (
                    not stamp_value.is_finite()
                    or stamp_value <= 0
                    or not price.is_finite()
                    or price <= 0
                ):
                    raise ValueError("Invalid tick.")

                tick_time = datetime.fromtimestamp(
                    float(stamp_value) - PO_TIME_OFFSET_SECONDS,
                    timezone.utc
                )

                minute = tick_time.replace(second=0, microsecond=0)

                if minute >= current_minute:
                    continue

                valid_ticks += 1
                tick_minutes.add(minute)

            except (
                ValueError, TypeError, InvalidOperation,
                OverflowError, OSError
            ):
                invalid_ticks += 1
    else:
        invalid_ticks += 1

    # 4. ?????????? ? ???????? ????????????? ???? ???????.
    ordered_minutes = sorted(merged)

    gaps = []

    for previous, following in zip(
        ordered_minutes, ordered_minutes[1:]
    ):
        difference = int(
            (following - previous).total_seconds() // 60
        )

        if difference > 1:
            gaps.append((previous, following, difference - 1))

    missing_total = sum(item[2] for item in gaps)

    ordered = []

    for minute in ordered_minutes:
        values = merged[minute].copy()
        values["datetime_utc"] = minute.isoformat()
        ordered.append(values)

    # 5. ?????????? ??????????? ???????.
    if server_added or server_replaced or csv_duplicates or csv_out_of_order:
        file.replace_rows(ordered)
    if confirmed_history is not None:
        confirmed_history.update(server_bars)

    state["last_saved_minute"] = (
        ordered_minutes[-1] if ordered_minutes else None
    )

    pending = state.get("current_candle")
    if (
        pending is not None
        and state["last_saved_minute"] is not None
        and pending["minute"] <= state["last_saved_minute"]
    ):
        print(
            "RECOVERY: pending candle already covered by server history:",
            pending["minute"].isoformat(),
        )
        state["current_candle"] = None

    counters["history_rows"] += len(candles)

    print(
        "HISTORY AUDIT V2:",
        f"csv_before={csv_before}",
        f"csv_invalid={csv_invalid}",
        f"csv_future_removed={csv_future}",
        f"csv_duplicates={csv_duplicates}",
    )

    print(
        "HISTORY SERVER:",
        f"received={len(candles)}",
        f"valid_unique={len(server_bars)}",
        f"added={server_added}",
        f"replaced={server_replaced}",
        f"duplicates={server_duplicates}",
        f"rejected={rejected}",
    )

    print(
        "HISTORY TICKS:",
        f"received={len(history_ticks) if isinstance(history_ticks, list) else 0}",
        f"valid={valid_ticks}",
        f"invalid={invalid_ticks}",
        f"minutes={len(tick_minutes)}",
        "used_for_ohlc=0",
    )

    print(
        "HISTORY INTEGRITY:",
        f"total={len(ordered)}",
        f"gaps={len(gaps)}",
        f"missing_minutes={missing_total}",
        f"first={ordered_minutes[0].isoformat() if ordered_minutes else 'none'}",
        f"last={state['last_saved_minute'].isoformat() if state['last_saved_minute'] else 'none'}",
    )

    for previous, following, count in gaps[:20]:
        print(
            "HISTORY GAP:",
            f"after={previous.isoformat()}",
            f"before={following.isoformat()}",
            f"missing={count}",
        )

    print(
        "HISTORY RESTORED:",
        f"total_csv={len(ordered)}",
        f"server_added={server_added}",
        f"server_replaced={server_replaced}",
        f"rejected={rejected}",
    )
    return set(server_bars)


async def run_session(token, writer, file, state,
                      counters, recovering):

    async with websockets.connect(
        URL,
        origin="https://pocketoption.com",
        open_timeout=OPEN_TIMEOUTS[state.get("open_timeout_step", 0)],
        close_timeout=5,
        ping_interval=None,
        max_size=10_000_000,
    ) as ws:

        state["open_timeout_step"] = 0
        session_started = time.monotonic()
        confirmed_history = {}
        ready = False
        history_pages_requested = 0
        history_page_pending = False
        history_deadline = None
        history_retry_at = None
        max_history_pages = 100

        async def request_history(at, span):
            nonlocal history_pages_requested, history_page_pending, history_deadline, history_retry_at
            history_retry_at = None
            if history_pages_requested >= max_history_pages:
                print("HISTORY: maximum page limit reached.")
                return
            request = {
                "asset": ASSET, "index": None, "time": at, "offset": span,
                "period": PERIOD,
            }
            await ws.send("42" + json.dumps(["loadHistoryPeriod", request], separators=(",", ":")))
            history_pages_requested += 1
            history_page_pending = True
            history_deadline = time.monotonic() + HISTORY_RESPONSE_TIMEOUT
            print(f"HISTORY PAGE REQUESTED: {history_pages_requested}, offset={span}s, EURUSD M1.")

        async def accept_period_history(response):
            nonlocal ready, history_page_pending, history_deadline, history_retry_at
            if not history_page_pending:
                print("HISTORY: response without pending request; skipped.")
                return
            if response.get("asset") != ASSET or response.get("period") != PERIOD:
                print("HISTORY: response asset or period differs from pending request.")
                return

            history_page_pending = False
            history_deadline = None
            rows = response.get("data")
            keys = ("time", "open", "close", "high", "low")
            candles = [
                [row[key] for key in keys]
                for row in rows
            ] if isinstance(rows, list) and all(
                isinstance(row, dict) and all(key in row for key in keys) for row in rows
            ) else []
            print(f"LOAD HISTORY PARSED: asset={ASSET} period={PERIOD} converted={len(candles)}")
            # Pagination returns Unix UTC timestamps. The subscription snapshot
            # has different prices and is not part of this archive.
            minutes = merge_history_candles(
                {"asset": ASSET, "period": PERIOD, "candles": candles},
                file, writer, state, counters, timestamp_offset=0,
                confirmed_history=confirmed_history,
            )

            now = datetime.now(timezone.utc)
            boundary = now.replace(second=0, microsecond=0)
            missing = [
                boundary - timedelta(minutes=i)
                for i in range(1, LIVE_CONTEXT_MINUTES + 1)
                if boundary - timedelta(minutes=i) not in confirmed_history
            ]
            if not ready and (
                not missing or missing[0] < boundary - timedelta(minutes=275)
            ) and completed_window_ready(
                load_and_check(file.name, now=now, revision_window=LIVE_CONTEXT_MINUTES), now
            ):
                ready = True
                state["ready_since"] = time.monotonic()
                emit_status("CONNECTED", f"{ASSET}, M1")

            earliest = min(minutes) if minutes else None
            if earliest is not None and missing and missing[-1] < earliest:
                await request_history(int(earliest.timestamp()) - PERIOD, 51 * 60)
            elif not ready:
                if history_pages_requested >= max_history_pages:
                    raise TimeoutError("M1 recovery page limit reached before readiness")
                # The newest minute may have closed while older pages were in
                # flight. Ask for the latest window again after a short pause.
                history_retry_at = time.monotonic() + HISTORY_RETRY_SECONDS

        last_message_time = session_started
        heartbeat = {"ping": 0, "pong_sent": 0, "pong_received": 0}
        print("DIAG SESSION STARTED")

        first = await asyncio.wait_for(ws.recv(), timeout=15)
        last_message_time = time.monotonic()

        if not isinstance(first, str) or not first.startswith("0"):
            raise RuntimeError("Invalid Engine.IO handshake.")

        try:
            engineio_handshake = json.loads(first[1:])
            ping_interval_ms = int(engineio_handshake["pingInterval"])
            ping_timeout_ms = int(engineio_handshake["pingTimeout"])
            if ping_interval_ms <= 0 or ping_timeout_ms <= 0:
                raise ValueError("Non-positive heartbeat parameters.")
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise RuntimeError(
                f"Invalid Engine.IO heartbeat parameters: {error}"
            ) from error

        heartbeat["ping_interval_ms"] = ping_interval_ms
        heartbeat["ping_timeout_ms"] = ping_timeout_ms
        heartbeat["last_server_ping"] = time.monotonic()

        print("Engine.IO connected.")
        print(
            "HEARTBEAT CONFIG:",
            f"ping_interval={ping_interval_ms}ms",
            f"ping_timeout={ping_timeout_ms}ms",
        )

        await ws.send("40")

        connected = False

        deadline = time.monotonic() + 15
        while not connected:
            msg = await asyncio.wait_for(
                ws.recv(), timeout=min(deadline - time.monotonic(), heartbeat_remaining(heartbeat))
            )

            if msg == "2":
                await reply_to_ping(ws, heartbeat)

            elif isinstance(msg, str) and msg.startswith("40"):
                connected = True
                print("Socket.IO connected.")

        auth = {
            "token": token,
            "balance": 50000,
            "isFastHistory": True,
        }

        await ws.send(
            "42" + json.dumps(
                ["auth", auth],
                separators=(",", ":"),
            )
        )

        authenticated = False
        assets_received = False
        deadline = time.monotonic() + 30

        print("Waiting for guest authorization...")

        while time.monotonic() < deadline:
            try:
                msg = await asyncio.wait_for(
                    ws.recv(), timeout=min(deadline - time.monotonic(), heartbeat_remaining(heartbeat))
                )
            except asyncio.TimeoutError:
                heartbeat_remaining(heartbeat)
                continue

            if msg == "2":
                await reply_to_ping(ws, heartbeat)
                continue

            if isinstance(msg, str) and msg.startswith("451-"):
                event_name = (
                    msg.split('"')[1]
                    if '"' in msg else "unknown"
                )

                await recv_binary_attachment(ws, timeout=10, heartbeat=heartbeat)

                print("Server event:", event_name)

                if event_name == "successauth":
                    authenticated = True
                    print("Guest authorization successful.")

                elif event_name == "updateAssets":
                    assets_received = True
                    print("Asset list received.")

            if authenticated and assets_received:
                break

        if not authenticated:
            raise RuntimeError("Guest authorization not confirmed.")

        if not assets_received:
            raise RuntimeError("Asset list not received.")

        await ws.send(
            '42["changeSymbol",'
            '{"asset":"EURUSD","period":60}]'
        )

        print(f"Subscribed to {ASSET}, M1.")

        await request_history(time.time(), 150 * PERIOD)

        print("Waiting for market ticks. Ctrl+C to stop.")

        current = state.get("current_candle")
        if current is not None:
            print(
                "RECOVERY: continuing pending candle:",
                current["minute"].isoformat(),
            )
        last_status = time.monotonic()

        while True:
            now_monotonic = time.monotonic()
            if history_deadline is not None and now_monotonic >= history_deadline:
                if not ready:
                    raise TimeoutError(f"Requested M1 history page missing after {HISTORY_RESPONSE_TIMEOUT}s")
                # The active window is ready; this optional extension can expire.
                history_deadline = None
                history_page_pending = False
            if history_retry_at is not None and now_monotonic >= history_retry_at:
                await request_history(time.time(), 150 * PERIOD)
            remaining = heartbeat_remaining(heartbeat)
            receive_timeout = min(20.0, remaining)
            for deadline in (history_retry_at, history_deadline):
                if deadline is not None:
                    receive_timeout = min(receive_timeout, max(0.001, deadline - time.monotonic()))

            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=receive_timeout)
                last_message_time = time.monotonic()

            except asyncio.TimeoutError:
                if any(deadline is not None and time.monotonic() >= deadline
                       for deadline in (history_retry_at, history_deadline)):
                    continue
                silence = time.monotonic() - last_message_time
                print(
                    "DIAG SILENCE:",
                    f"{silence:.1f}s",
                    f"receive_timeout={min(20.0, remaining):.1f}s",
                    f"ping={heartbeat['ping']}",
                    f"pong_sent={heartbeat['pong_sent']}",
                    f"pong_received={heartbeat['pong_received']}",
                )
                continue

            if msg == "2":
                await reply_to_ping(ws, heartbeat)
                continue

            if msg == "3":
                heartbeat["pong_received"] += 1
                continue

            if isinstance(msg, str):
                if msg.startswith("42"):
                    try:
                        packet = json.loads(msg[2:])
                    except (json.JSONDecodeError, TypeError):
                        packet = None

                    if (
                        isinstance(packet, list)
                        and len(packet) >= 2
                        and packet[0] == "loadHistoryPeriodFast"
                        and isinstance(packet[1], dict)
                    ):
                        await accept_period_history(packet[1])
                        current = state.get("current_candle")

                    continue

                if msg.startswith("451-"):
                    event_name = (
                        msg.split('"')[1]
                        if '"' in msg else "unknown"
                    )

                    print("Stream event:", event_name)

                    msg = await recv_binary_attachment(
                        ws, timeout=10, heartbeat=heartbeat
                    )
                else:
                    continue

            if not isinstance(msg, bytes):
                continue

            counters["binary_total"] += 1

            payload = parse_tick_rows(msg)
            if event_name == "updateHistoryNewFast":
                counters["history_messages"] += 1
                print("HISTORY: subscription snapshot skipped; waiting for requested period pages.")
                continue

            if event_name == "loadHistoryPeriodFast" and isinstance(payload, dict):
                await accept_period_history(payload)
                current = state.get("current_candle")
                continue

            if event_name != "updateStream":
                counters["other_messages"] += 1
                continue
            counters["stream_messages"] += 1
            if not isinstance(payload, list):
                print("DIAG INVALID STRUCTURE:", type(payload).__name__)
                continue
            rows = payload
            counters["stream_rows"] += len(rows)

            for row in rows:
                if counters.get("debug_rows", 0) < 5:
                    print("DEBUG RAW TICK ROW:", repr(row))
                    counters["debug_rows"] = counters.get("debug_rows", 0) + 1

                if not isinstance(row, list) or len(row) < 3:
                    counters["invalid_rows"] += 1
                    continue

                if row[0] != ASSET:
                    continue

                counters["stream_eurusd"] += 1

                try:
                    stamp = float(row[1])
                    price = Decimal(str(row[2]))

                    if not price.is_finite() or price <= 0:
                        raise ValueError("Invalid price.")

                    if stamp <= 0:
                        raise ValueError("Invalid timestamp.")

                    corrected_stamp = stamp - PO_TIME_OFFSET_SECONDS

                    tick_time = datetime.fromtimestamp(
                        corrected_stamp, timezone.utc
                    )

                    if event_name == "updateStream":
                        if counters.get("debug_live_time", 0) < 10:
                            now_utc = datetime.now(timezone.utc)
                            print(
                                "DEBUG LIVE TIME:",
                                "event=", event_name,
                                "tick_utc=", tick_time.isoformat(),
                                "windows_utc=", now_utc.isoformat(),
                                "difference_sec=",
                                round(now_utc.timestamp() - corrected_stamp, 3)
                            )
                            counters["debug_live_time"] = (
                                counters.get("debug_live_time", 0) + 1
                            )

                except (
                    ValueError,
                    TypeError,
                    InvalidOperation,
                    OverflowError,
                    OSError,
                ):
                    counters["rejected"] += 1
                    continue

                age = datetime.now(timezone.utc).timestamp() - corrected_stamp

                if age > MAX_TICK_AGE_SECONDS:
                    counters["rejected"] += 1
                    counters["old_ticks"] += 1
                    continue

                if age < -MAX_FUTURE_SECONDS:
                    counters["rejected"] += 1
                    counters["future_ticks"] += 1
                    continue

                minute = tick_time.replace(second=0, microsecond=0)

                if (
                    state["last_saved_minute"] is not None
                    and minute <= state["last_saved_minute"]
                ):
                    counters["saved_minute_ticks"] += 1
                    continue

                current, closed, accepted = aggregate_observed_tick(current, tick_time, price)
                if not accepted:
                    counters["rejected"] += 1
                    continue
                state["current_candle"] = current
                if closed is not None:
                    save_candle(writer, file, closed)
                    state["last_saved_minute"] = closed["minute"]

                # A session starting mid-minute has only part of that bar.
                # If ticks cross into the next minute, obtain the full closed
                # candle from period history before resuming the ready state.
                expected_closed = minute - timedelta(minutes=1)
                last_saved = state["last_saved_minute"]
                if ready and (last_saved is None or last_saved < expected_closed):
                    ready = False
                    confirmed_history.clear()
                    history_pages_requested = 0
                    detail = f"Missing closed M1 candle through {expected_closed.isoformat()}"
                    emit_status("CONNECTING", detail)
                    if not history_page_pending:
                        await request_history(time.time(), 150 * PERIOD)

                if ready and current["complete"]:
                    emit_live_tick(tick_time, price, current)

                counters["received"] += 1

            if time.monotonic() - last_status >= 30:
                current_minute = (
                    current["minute"].isoformat()
                    if current else "waiting"
                )

                print(
                    f"Status: accepted={counters['received']}, "
                    f"rejected={counters['rejected']}, "
                    f"current={current_minute}"
                )
                print(
                    "DIAG:",
                    f"binary={counters['binary_total']}",
                    f"stream_msg={counters['stream_messages']}",
                    f"history_msg={counters['history_messages']}",
                    f"other_msg={counters['other_messages']}",
                    f"ping={heartbeat['ping']}",
                    f"pong_sent={heartbeat['pong_sent']}",
                    f"pong_received={heartbeat['pong_received']}",
                    f"session_min={(time.monotonic() - session_started) / 60:.1f}",
                )
                print(
                    "DIAG ROWS:",
                    f"stream={counters['stream_rows']}",
                    f"history={counters['history_rows']}",
                    f"stream_EURUSD={counters['stream_eurusd']}",
                    f"history_EURUSD={counters['history_eurusd']}",
                    f"invalid={counters['invalid_rows']}",
                )
                print(
                    "DIAG FILTERS:",
                    f"old={counters['old_ticks']}",
                    f"future={counters['future_ticks']}",
                    f"saved_minute={counters['saved_minute_ticks']}",
                    f"recovery={counters['recovery_skips']}",
                )

                last_status = time.monotonic()


async def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    token = os.environ.pop("HYDRA_GUEST_TOKEN", "").strip()

    if not token:
        token = getpass.getpass(
            "Enter guest token (hidden input): "
        ).strip()

    if not token:
        raise RuntimeError("Empty guest token.")

    repaired = repair_timestamp_bom(CSV_PATH)
    if repaired:
        print(f"CANDLE ARCHIVE REPAIR: removed {repaired} embedded timestamp BOM(s).", flush=True)

    state = {
        "last_saved_minute": load_last_saved_minute(),
        "current_candle": None,
    }

    if state["last_saved_minute"]:
        print("Last saved candle:", state["last_saved_minute"].isoformat())

    file_exists = CSV_PATH.exists() and CSV_PATH.stat().st_size > 0

    counters = {
        "received": 0,
        "rejected": 0,
        "binary_total": 0,
        "history_messages": 0,
        "stream_messages": 0,
        "other_messages": 0,
        "history_rows": 0,
        "stream_rows": 0,
        "history_eurusd": 0,
        "stream_eurusd": 0,
        "old_ticks": 0,
        "future_ticks": 0,
        "saved_minute_ticks": 0,
        "recovery_skips": 0,
        "invalid_rows": 0,
    }

    with CandleArchive(CSV_PATH) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=[
                "datetime_utc",
                "open",
                "high",
                "low",
                "close",
            ],
        )

        if not file_exists:
            writer.writeheader()
            file.flush()

        attempt = 0
        retry_delay = 1

        while True:
            state["ready_since"] = None
            try:
                if attempt:
                    print(
                        f"\nConnection attempt #{attempt + 1}"
                    )
                else:
                    print("\nStarting guest feed...")

                try:
                    log_connection_event("CONNECTING", attempt + 1)
                except OSError as log_error:
                    print("CONNECTION LOG ERROR:", log_error, flush=True)
                emit_status("CONNECTING", f"??????? #{attempt + 1}")

                await run_session(
                    token,
                    writer,
                    file,
                    state,
                    counters,
                    recovering=(attempt > 0),
                )

            except asyncio.CancelledError:
                raise

            except Exception as error:
                # The interrupted minute must be recovered from historical OHLC,
                # not continued using ticks from a different connection.
                state["current_candle"] = None
                if isinstance(error, TimeoutError) and "opening handshake" in str(error):
                    state["open_timeout_step"] = min(
                        state.get("open_timeout_step", 0) + 1, len(OPEN_TIMEOUTS) - 1
                    )
                attempt += 1
                ready_since = state["ready_since"]
                if ready_since is not None and time.monotonic() - ready_since >= STABLE_SESSION_SECONDS:
                    retry_delay = 1
                delay = min(retry_delay, MAX_RECONNECT_DELAY)
                retry_delay = min(delay * 2, MAX_RECONNECT_DELAY)

                emit_status(
                    "DISCONNECTED",
                    f"{type(error).__name__}: {error}"
                )
                try:
                    log_connection_event("CONNECTION_LOST", attempt, f"{type(error).__name__}: {error}")
                except OSError as log_error:
                    print("CONNECTION LOG ERROR:", log_error, flush=True)
                print(
                    "\nCONNECTION LOST:",
                    type(error).__name__,
                    repr(error),
                )

                print(
                    f"Reconnecting in {delay} seconds..."
                )

                await asyncio.sleep(delay)


if __name__ == "__main__":
    try:
        with process_lock(DATA_DIR / ".collector.lock"):
            asyncio.run(main())

    except KeyboardInterrupt:
        print("\nGuest feed stopped. Open candle was not saved.")

    except Exception as error:
        print(
            "\nFATAL ERROR:",
            type(error).__name__,
            repr(error),
        )
        raise SystemExit(1) from error
