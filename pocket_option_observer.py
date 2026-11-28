
import asyncio
import sys
import csv
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import keyring

from pocket_option import PocketOptionClient
from pocket_option.constants import Regions
from pocket_option.middlewares import (
    MakeJsonOnMiddleware,
    FixTypesMiddleware,
)
from pocket_option.models import (
    Asset,
    AuthorizationData,
    UpdateCloseValueItem,
)


if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys.executable).resolve().parents[2]
else:
    BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = BASE_DIR / "observer_data"
CSV_PATH = DATA_DIR / "eurusd_candles.csv"

CSV_HEADER = ["datetime_utc", "open", "high", "low", "close"]

CREDENTIAL_SERVICE = "HydraAI-PocketOption-DEMO"

PLATFORM = 2
IS_FAST_HISTORY = True
IS_OPTIMIZED = True

AUTH_TIMEOUT = 30
EMIT_TIMEOUT = 10
RECONNECT_DELAY = 5

# Р”РёР°РіРЅРѕСЃС‚РёС‡РµСЃРєРёРµ РїРѕСЂРѕРіРё
TICK_INACTIVITY_SECONDS = 30
PRICE_FREEZE_SECONDS = 180
MAX_TICK_AGE_SECONDS = 120
MAX_FUTURE_TICK_SECONDS = 60
DIAGNOSTICS_INTERVAL = 60

current_candle = None
last_saved_minute = None
last_tick_timestamp = None

tick_count = 0
last_tick_received_monotonic = None
last_tick_price = None
last_price_change_monotonic = None
price_frozen = False


def price_text(value):
    return format(value, "f")


def reset_connection_diagnostics():
    global last_tick_received_monotonic
    global last_tick_price
    global last_price_change_monotonic
    global price_frozen

    last_tick_received_monotonic = None
    last_tick_price = None
    last_price_change_monotonic = None
    price_frozen = False


def read_last_saved_minute():
    global last_saved_minute

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0:
        with CSV_PATH.open("w", newline="", encoding="utf-8") as file:
            csv.writer(file).writerow(CSV_HEADER)
        return

    with CSV_PATH.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)

        if reader.fieldnames != CSV_HEADER:
            raise RuntimeError(
                "CSV header does not match expected format."
            )

        last_row = None
        for row in reader:
            last_row = row

    if last_row is None:
        return

    saved_time = datetime.fromisoformat(last_row["datetime_utc"])

    if saved_time.tzinfo is None:
        raise RuntimeError("Last CSV timestamp has no timezone.")

    last_saved_minute = (
        saved_time.astimezone(timezone.utc)
        .replace(second=0, microsecond=0)
    )


def save_candle(candle):
    global last_saved_minute

    minute = candle["minute"]

    if last_saved_minute is not None and minute <= last_saved_minute:
        return

    row = [
        minute.isoformat(timespec="seconds"),
        price_text(candle["open"]),
        price_text(candle["high"]),
        price_text(candle["low"]),
        price_text(candle["close"]),
    ]

    with CSV_PATH.open("a", newline="", encoding="utf-8") as file:
        csv.writer(file).writerow(row)
        file.flush()

    last_saved_minute = minute

    print(
        f"[CANDLE] {row[0]} | "
        f"O={row[1]} H={row[2]} "
        f"L={row[3]} C={row[4]}",
        flush=True,
    )


def process_tick(item):
    global current_candle
    global last_tick_timestamp
    global tick_count
    global last_tick_received_monotonic
    global last_tick_price
    global last_price_change_monotonic
    global price_frozen

    if item.asset.value != "EURUSD":
        return

    try:
        timestamp = float(item.timestamp)
        price = Decimal(str(item.value))

        if not price.is_finite() or price <= 0:
            return

        now_utc = datetime.now(timezone.utc)
        now_timestamp = now_utc.timestamp()

        if timestamp < now_timestamp - MAX_TICK_AGE_SECONDS:
            print(
                f"[STALE_TICK] Old tick rejected. "
                f"Age={now_timestamp - timestamp:.1f}s",
                flush=True,
            )
            return

        if timestamp > now_timestamp + MAX_FUTURE_TICK_SECONDS:
            print("[FUTURE_TICK] Future timestamp rejected.", flush=True)
            return

        tick_time = datetime.fromtimestamp(timestamp, timezone.utc)

    except (ValueError, TypeError, OverflowError, InvalidOperation):
        print("[WARNING] Invalid tick skipped.", flush=True)
        return

    if last_tick_timestamp is not None and timestamp < last_tick_timestamp:
        print("[OLD_TIMESTAMP] Out-of-order tick rejected.", flush=True)
        return

    last_tick_timestamp = timestamp
    tick_count += 1

    received_at = time.monotonic()
    last_tick_received_monotonic = received_at

    # РљРѕРЅС‚СЂРѕР»СЊ РґРІРёР¶РµРЅРёСЏ С†РµРЅС‹
    if last_tick_price is None:
        last_tick_price = price
        last_price_change_monotonic = received_at

    elif price != last_tick_price:
        if price_frozen:
            print(
                f"[PRICE_RESUMED] Price changed: "
                f"{last_tick_price} -> {price}",
                flush=True,
            )

        last_tick_price = price
        last_price_change_monotonic = received_at
        price_frozen = False

    elif last_price_change_monotonic is not None:
        unchanged_seconds = received_at - last_price_change_monotonic

        if (
            unchanged_seconds >= PRICE_FREEZE_SECONDS
            and not price_frozen
        ):
            price_frozen = True

            print(
                f"[PRICE_FROZEN] Price {price} unchanged for "
                f"{unchanged_seconds:.0f} seconds. "
                f"Current candle discarded.",
                flush=True,
            )

            current_candle = None

    # РџСЂРё Р·Р°РІРёСЃС€РµР№ С†РµРЅРµ СЃРІРµС‡Рё РЅРµ СЃРѕР·РґР°С‘Рј Рё РЅРµ СЃРѕС…СЂР°РЅСЏРµРј.
    if price_frozen:
        return

    minute = tick_time.replace(second=0, microsecond=0)

    if last_saved_minute is not None and minute <= last_saved_minute:
        return

    if current_candle is None:
        if last_saved_minute is not None:
            gap = (minute - last_saved_minute).total_seconds()

            if gap > 60:
                print(
                    f"[GAP] No continuous data between "
                    f"{last_saved_minute.isoformat()} and "
                    f"{minute.isoformat()}",
                    flush=True,
                )

        current_candle = {
            "minute": minute,
            "open": price,
            "high": price,
            "low": price,
            "close": price,
        }
        return

    if minute < current_candle["minute"]:
        return

    if minute == current_candle["minute"]:
        current_candle["high"] = max(current_candle["high"], price)
        current_candle["low"] = min(current_candle["low"], price)
        current_candle["close"] = price
        return

    previous_minute = current_candle["minute"]
    save_candle(current_candle)

    if (minute - previous_minute).total_seconds() > 60:
        print(
            f"[GAP] Missing market data between "
            f"{previous_minute.isoformat()} and {minute.isoformat()}",
            flush=True,
        )

    current_candle = {
        "minute": minute,
        "open": price,
        "high": price,
        "low": price,
        "close": price,
    }


async def monitor_feed(disconnected):
    last_report = time.monotonic()

    while not disconnected.is_set():
        await asyncio.sleep(5)

        now = time.monotonic()

        if last_tick_received_monotonic is None:
            inactivity = None
        else:
            inactivity = now - last_tick_received_monotonic

        if inactivity is not None and inactivity >= TICK_INACTIVITY_SECONDS:
            print(
                f"[FEED_INACTIVE] No valid EURUSD ticks for "
                f"{inactivity:.1f} seconds.",
                flush=True,
            )

            disconnected.set()
            return

        if now - last_report >= DIAGNOSTICS_INTERVAL:
            if last_tick_received_monotonic is None:
                last_tick_text = "NO TICKS"
            else:
                last_tick_text = (
                    f"{inactivity:.1f} seconds ago"
                )

            if last_price_change_monotonic is None:
                unchanged_text = "UNKNOWN"
            else:
                unchanged_text = (
                    f"{now - last_price_change_monotonic:.1f} seconds"
                )

            print(
                f"[DIAGNOSTICS] "
                f"Ticks={tick_count} | "
                f"Last tick={last_tick_text} | "
                f"Price={last_tick_price} | "
                f"Unchanged={unchanged_text} | "
                f"Frozen={price_frozen}",
                flush=True,
            )

            last_report = now


async def run_connection(authorization):
    global current_candle

    reset_connection_diagnostics()

    disconnected = asyncio.Event()
    subscribed = False
    monitor_task = None

    client = PocketOptionClient(
        middlewares=[
            MakeJsonOnMiddleware(),
            FixTypesMiddleware(),
        ],
        reconnection=False,
        logger=False,
        handle_sigint=False,
    )

    session_started = None

    async def on_connect():
        nonlocal session_started
        session_started = time.monotonic()
        print("[CONNECTED] DEMO WebSocket connected.", flush=True)
        print("[AUTH] Sending authorization...", flush=True)

        await asyncio.wait_for(
            client.emit.auth(authorization),
            timeout=EMIT_TIMEOUT,
        )

        print("[AUTH] Authorization request sent.", flush=True)

    async def on_success_auth(_event):
        print("[AUTH] DEMO authorization confirmed.", flush=True)

    async def on_disconnect(reason=None):
        disconnected.set()

    async def on_ticks(items: list[UpdateCloseValueItem]):
        for item in items:
            process_tick(item)

    client.on.connect(on_connect)
    client.on.success_auth(on_success_auth)
    client.on.disconnect(on_disconnect)
    original_disconnect_handler = client.sio.handlers["/"]["disconnect"]

    async def on_socket_disconnect(reason):
        elapsed = (
            time.monotonic() - session_started
            if session_started is not None
            else 0
        )
        print(
            f"[DISCONNECT] WebSocket connection lost. "
            f"Engine.IO reason: {reason!r} | "
            f"Session duration: {elapsed:.1f}s",
            flush=True,
        )
        await original_disconnect_handler()

    client.sio.handlers["/"]["disconnect"] = on_socket_disconnect
    client.on.update_close_value(on_ticks)

    try:
        print("[CONNECT] Connecting to DEMO...", flush=True)

        await client.connect(
            url=Regions.DEMO,
            wait=True,
            wait_timeout=10,
            retry=False,
        )

        await client.wait_for_authorization(timeout=AUTH_TIMEOUT)

        if disconnected.is_set():
            raise ConnectionError("Disconnected during authorization.")

        print("[SUBSCRIBE] Subscribing to EURUSD...", flush=True)

        await asyncio.wait_for(
            client.emit.subscribe_to_asset(Asset.EURUSD),
            timeout=EMIT_TIMEOUT,
        )

        subscribed = True

        print("[RUNNING] Collecting EURUSD candles.", flush=True)
        print("[INFO] Automatic reconnect is enabled.", flush=True)
        print(
            f"[INFO] Tick inactivity threshold: "
            f"{TICK_INACTIVITY_SECONDS}s",
            flush=True,
        )
        print(
            f"[INFO] Price freeze threshold: "
            f"{PRICE_FREEZE_SECONDS}s",
            flush=True,
        )

        monitor_task = asyncio.create_task(
            monitor_feed(disconnected)
        )

        await disconnected.wait()

        raise ConnectionError(
            "Feed became inactive or WebSocket disconnected."
        )

    finally:
        if monitor_task is not None:
            monitor_task.cancel()

            try:
                await monitor_task
            except asyncio.CancelledError:
                pass

        # Never save an unfinished candle after a disconnect.
        if current_candle is not None:
            print(
                "[CANDLE_DISCARDED] Unfinished candle was not saved.",
                flush=True,
            )
            current_candle = None

        if subscribed and client.sio.connected:
            try:
                await client.emit.unsubscribe_from_asset(Asset.EURUSD)
                print("[UNSUBSCRIBE] EURUSD unsubscribed.", flush=True)
            except Exception as exc:
                print(
                    f"[WARNING] Unsubscribe failed: "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )

        try:
            await client.disconnect()
            print(
                "[CLEANUP] Socket.IO client disconnected and cleaned up.",
                flush=True,
            )
        except Exception as exc:
            print(
                f"[WARNING] Disconnect cleanup: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
async def main():
    print("=== HydraAI | Pocket Option DEMO observer ===")
    print("Mode: READ ONLY")
    print("Asset: EURUSD")
    print(f"CSV: {CSV_PATH}")
    print()

    read_last_saved_minute()

    if last_saved_minute is not None:
        print(
            f"[HISTORY] Last saved candle: "
            f"{last_saved_minute.isoformat()}"
        )
    else:
        print("[HISTORY] No previous candles found.")

    # Credentials are loaded only from Windows Credential Manager.
    # Refuse any other keyring backend; never fall back to plaintext input/files.
    try:
        backend = keyring.get_keyring()
        if type(backend).__name__ != "WinVaultKeyring":
            print(
                "[ERROR] Windows Credential Manager backend is not active. "
                "Observer will not start."
            )
            return

        session = keyring.get_password(CREDENTIAL_SERVICE, "session")
        uid_text = keyring.get_password(CREDENTIAL_SERVICE, "uid")

    except Exception as exc:
        print(
            f"[CREDENTIAL ERROR] Could not read Windows Credential Manager "
            f"({type(exc).__name__}). Observer will not start."
        )
        return

    if not session or not uid_text:
        print(
            "[ERROR] DEMO credentials are missing from Windows Credential "
            "Manager. Run save_demo_credentials.py first."
        )
        return

    try:
        uid = int(uid_text)
        if uid <= 0:
            raise ValueError
    except (TypeError, ValueError):
        print(
            "[ERROR] Stored DEMO UID is invalid. "
            "Run save_demo_credentials.py again."
        )
        return

    print("[CREDENTIALS] DEMO session and UID loaded securely.")

    authorization = AuthorizationData(
        session=session,
        is_demo=1,
        uid=uid,
        platform=PLATFORM,
        is_fast_history=IS_FAST_HISTORY,
        is_optimized=IS_OPTIMIZED,
    )

    attempt = 0

    print()
    print("[INFO] Press Ctrl+C to stop the observer.")
    print("[INFO] Automatic trading is disabled.")
    print()

    while True:
        attempt += 1

        print(
            f"[SESSION] Connection attempt #{attempt}",
            flush=True,
        )

        try:
            await run_connection(authorization)

        except asyncio.CancelledError:
            raise

        except Exception as exc:
            print(
                f"[CONNECTION ERROR] {type(exc).__name__}: {exc}",
                flush=True,
            )

        print(
            f"[RECONNECT] Retrying in {RECONNECT_DELAY} seconds...",
            flush=True,
        )

        await asyncio.sleep(RECONNECT_DELAY)


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\n[STOP] Observer stopped by user.")

    except Exception as exc:
        print(f"[FATAL ERROR] {type(exc).__name__}: {exc}")

