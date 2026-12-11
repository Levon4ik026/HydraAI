"""Offline recovery through two loopback WebSocket connections."""
import asyncio
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

import guest_feed_reconnect as feed

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from guest_feed_reconnect import merge_history_candles
from hydra_data_quality import completed_window_ready, load_and_check
from hydra_demo.candle_archive import CandleArchive
from hydra_demo.feed_status import ready_session


def check_recovery(tmp_path):
    boundary = datetime(2026, 11, 30, 15, tzinfo=timezone.utc)
    rows = [
        [int((boundary - timedelta(minutes=i)).timestamp()), 1, 1, 1, 1]
        for i in range(275, 0, -1)
    ]
    batches = iter((rows[:120] + rows[121:], rows[120:121]))
    path = tmp_path / "candles.csv"

    async def send_batch(socket):
        await socket.send(json.dumps(next(batches)))

    async def run():
        async with serve(send_batch, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            with CandleArchive(path) as archive:
                writer = csv.DictWriter(archive, fieldnames=CandleArchive.fields)
                writer.writeheader()
                state = {}
                counters = {"history_rows": 0}
                for expected in (False, True):
                    async with connect(f"ws://127.0.0.1:{port}", proxy=None) as socket:
                        candles = json.loads(await asyncio.wait_for(socket.recv(), 3))
                        merge_history_candles(
                            {"asset": "EURUSD", "period": 60, "candles": candles},
                            archive, writer, state, counters, timestamp_offset=0,
                        )
                        quality = load_and_check(path, now=boundary)
                        assert len(quality["candles"]) == (275 if expected else 274)
                        assert completed_window_ready(quality, boundary) is expected
                        await asyncio.wait_for(socket.wait_closed(), 3)
                assert not completed_window_ready(quality, boundary + timedelta(minutes=1))

    with patch("guest_feed_reconnect.datetime", wraps=datetime) as clock:
        clock.now.return_value = boundary
        asyncio.run(run())


class LoopbackRecoveryTests(unittest.TestCase):
    def test_recover_missing_minute_after_disconnect(self):
        with TemporaryDirectory() as directory:
            check_recovery(Path(directory))

    def test_disconnect_visible_when_log_write_fails(self):
        def log(event, *args):
            if event == "CONNECTION_LOST":
                raise OSError("log unavailable")

        with TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(feed, "DATA_DIR", root),
                patch.object(feed, "CSV_PATH", root / "candles.csv"),
                patch.dict(feed.os.environ, {"HYDRA_GUEST_TOKEN": "fixture"}),
                patch.object(feed, "run_session", new_callable=AsyncMock) as session,
                patch.object(feed, "log_connection_event", side_effect=log),
                patch.object(feed, "emit_status") as status,
                patch.object(feed, "MAX_RECONNECT_DELAY", 0),
            ):
                session.side_effect = [TimeoutError("heartbeat"), asyncio.CancelledError]
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(feed.main())
                self.assertEqual([call.args[0] for call in status.call_args_list],
                                 ["CONNECTING", "DISCONNECTED", "CONNECTING"])
                self.assertTrue(session.await_args.kwargs["recovering"])

    def test_collector_retries_and_waits_for_current_session(self):
        self.check_collector_retry()

    def test_window_moves_between_history_pages(self):
        self.check_collector_retry(roll_minute=True)

    def test_disconnect_discards_incomplete_session_history(self):
        self.check_collector_retry(interrupt_history=True)

    def test_ready_session_receives_close_without_status(self):
        self.check_collector_retry(empty_close=True)

    def test_period_history_wins_over_different_subscription_snapshot_at_minute_rollover(self):
        self.check_collector_retry(revision_conflicts=True)

    def check_collector_retry(self, *, roll_minute=False, interrupt_history=False, empty_close=False,
                              revision_conflicts=False):
        boundary = (datetime(2026, 12, 11, 16, 45, tzinfo=timezone.utc) if revision_conflicts
                    else datetime(2026, 11, 30, 15, tzinfo=timezone.utc))
        minutes = [boundary - timedelta(minutes=i) for i in range(275, 0, -1)]

        async def run(root):
            path = root / "eurusd_guest_candles.csv"
            marker = root / "session.json"
            original_emit_status = feed.emit_status
            with CandleArchive(path) as archive:
                archive.replace_rows([
                    dict(datetime_utc=minute.isoformat(), open=1, high=2, low=1, close=2)
                    if revision_conflicts and i >= 162 else
                    dict(datetime_utc=minute.isoformat(), open=1, high=1, low=1, close=1)
                    for i, minute in enumerate(minutes)
                ])

            if revision_conflicts:
                journal = root / "candle_revision_log.csv"
                journal.write_text("datetime_utc,field,old_value,server_value\n" + "".join(
                    f"{minute.isoformat()},close,2,1\n" for minute in minutes[-113:]
                ), encoding="utf-8")
                # The last row also has the encoding error from the previous release.
                original = path.read_bytes()
                last = minutes[-1].isoformat().encode()
                path.write_bytes(original.replace(last, b"\xef\xbb\xbf" + last))

            events = asyncio.Queue()
            connection_count = 0
            connected_statuses = []

            def emit_status(status, details):
                original_emit_status(status, details)
                self.assertEqual(ready_session() is not None, status == "CONNECTED")
                if status == "CONNECTED":
                    connected_statuses.append(status)
                events.put_nowait((status, details))

            async def server_session(socket):
                nonlocal connection_count
                connection_count += 1
                first_session = connection_count == 1
                await socket.send('0{"pingInterval":200,"pingTimeout":300}')
                self.assertEqual(await socket.recv(), "40")
                await socket.send("40")
                await socket.recv()
                await socket.send('451-["successauth"]')
                await socket.send("2")
                self.assertEqual(await socket.recv(), "3")
                await socket.send(b"{}")
                await socket.send('451-["updateAssets"]')
                await socket.send(b"{}")
                await socket.recv()
                request = await socket.recv()
                self.assertEqual(json.loads(request[2:])[0], "loadHistoryPeriod")
                if first_session and not interrupt_history:
                    # File is fresh, but this session has provided no candles.
                    await socket.wait_closed()
                    return

                def row(minute):
                    return dict(time=int(minute.timestamp()), open=1, high=1, low=1, close=1)

                async def send_page(page, *, text=False):
                    self.assertFalse(connected_statuses)
                    payload = dict(asset=feed.ASSET, period=feed.PERIOD, data=page)
                    if text:
                        await socket.send("42" + json.dumps(["loadHistoryPeriodFast", payload]))
                    else:
                        await socket.send('451-["loadHistoryPeriodFast"]')
                        await socket.send(json.dumps(payload).encode())
                    # Pong synchronizes after merge. The next history request
                    # may arrive first if the collector still needs older bars.
                    await socket.send("2")
                    requests = []
                    while (message := await socket.recv()) != "3":
                        event, request = json.loads(message[2:])
                        self.assertEqual(event, "loadHistoryPeriod")
                        requests.append(request)
                    return requests

                if revision_conflicts:
                    # Replay the order and dimensions in the user's journal.
                    await socket.send('451-["updateHistoryNewFast"]')
                    await socket.send(json.dumps(dict(asset=feed.ASSET, period=feed.PERIOD, candles=[
                        [int(minute.timestamp()) + feed.PO_TIME_OFFSET_SECONDS, 1, 2, 2, 1]
                        for minute in minutes[-98:]
                    ])).encode())
                    first_page = [row(minute) for minute in minutes[-149:]] + [row(boundary)]
                    self.assertEqual(first_page[0]["time"], 1796998560)
                    older = await send_page(first_page)
                    self.assertEqual(older[0]["time"], first_page[0]["time"] - 60)
                    self.assertFalse(connected_statuses)
                    clock.now.return_value = boundary + timedelta(minutes=1, seconds=1)
                    earlier = [minutes[0] - timedelta(minutes=i) for i in range(24, 0, -1)]
                    await send_page([row(minute) for minute in earlier + minutes[:-149]], text=True)
                    self.assertFalse(connected_statuses)
                    event, request = json.loads((await socket.recv())[2:])
                    self.assertEqual(event, "loadHistoryPeriod")
                    self.assertEqual(request["offset"], 150 * 60)
                    await send_page([row(minutes[-1]), row(boundary)])
                    await socket.wait_closed()
                    return

                candles = [row(minute) for minute in minutes]
                if interrupt_history:
                    if first_session:
                        await send_page(candles[:-1])
                        await socket.close(code=1011, reason="fixture: interrupted history")
                        return
                    await send_page(candles[-1:])
                    await send_page(candles[:-1])
                else:
                    await send_page(candles[:-1])
                    if roll_minute:
                        clock.now.return_value = boundary + timedelta(minutes=1)
                    await send_page(candles[-1:])
                    if roll_minute:
                        await send_page([row(boundary)])
                if empty_close:
                    await socket.close(code=None)
                else:
                    await socket.wait_closed()

            async with serve(server_session, "127.0.0.1", 0) as server:
                port = server.sockets[0].getsockname()[1]
                with (
                    patch.object(feed, "URL", f"ws://127.0.0.1:{port}"),
                    patch.object(feed, "DATA_DIR", root),
                    patch.object(feed, "CSV_PATH", path),
                    patch.object(feed, "LOG_PATH", root / "connections.csv"),
                    patch.object(feed, "MAX_RECONNECT_DELAY", 0),
                    patch.object(feed, "HISTORY_RETRY_SECONDS", 0.05),
                    patch.dict(feed.os.environ, {"HYDRA_GUEST_TOKEN": "fixture",
                                                 "HYDRA_V7_FEED_MARKER": str(marker)}),
                    patch.object(feed, "emit_status", side_effect=emit_status),
                    patch.object(feed, "datetime", wraps=datetime) as clock,
                ):
                    clock.now.return_value = boundary + timedelta(seconds=58) if revision_conflicts else boundary
                    task = asyncio.create_task(feed.main())
                    try:
                        observed = [await asyncio.wait_for(events.get(), 3) for _ in range(5)]
                        self.assertEqual([status for status, _ in observed], [
                            "CONNECTING", "DISCONNECTED", "CONNECTING",
                            "CONNECTED", "DISCONNECTED",
                        ])
                        self.assertIn(
                            "interrupted history" if interrupt_history else "heartbeat missed",
                            observed[1][1],
                        )
                        self.assertIn(
                            "received 1005" if empty_close else "heartbeat missed",
                            observed[4][1],
                        )
                        if revision_conflicts:
                            restored_at = boundary + timedelta(minutes=1)
                            restored = load_and_check(path, now=restored_at)
                            self.assertTrue(completed_window_ready(restored, restored_at))
                            self.assertEqual(restored["report"]["revision_conflict_minutes"], 0)
                            self.assertEqual({bar["close"] for bar in restored["candles"]}, {1})
                            self.assertEqual(len(list(root.glob("*.csv.bak"))), 1)
                            with journal.open(newline="", encoding="utf-8") as stream:
                                audit = list(csv.DictReader(stream))
                            self.assertEqual(
                                len({entry["datetime_utc"] for entry in audit
                                     if entry["old_value"] == "2" and entry["confirmed_value"] == "1"}),
                                113,
                            )
                    finally:
                        task.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await task

        with TemporaryDirectory() as directory:
            asyncio.run(run(Path(directory)))

    def test_ping_during_attachment_renews_heartbeat(self):
        async def run():
            async def ping_between_packets(socket):
                await socket.send("2")
                self.assertEqual(await socket.recv(), "3")
                await socket.send(b"payload")

            async with serve(ping_between_packets, "127.0.0.1", 0) as server:
                port = server.sockets[0].getsockname()[1]
                async with connect(f"ws://127.0.0.1:{port}", proxy=None) as socket:
                    with patch.object(feed, "time") as clock:
                        clock.monotonic.return_value = 10
                        heartbeat = dict(ping=0, pong_sent=0, pong_received=0,
                                         last_server_ping=9, ping_interval_ms=1000,
                                         ping_timeout_ms=500)
                        payload = await feed.recv_binary_attachment(socket, heartbeat=heartbeat)
                        self.assertEqual(payload, b"payload")
                        self.assertEqual(heartbeat["last_server_ping"], 10)
                        self.assertEqual(feed.heartbeat_remaining(heartbeat), 1.5)

        asyncio.run(run())


    def test_retry_backoff_caps_at_thirty_seconds(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(feed, "DATA_DIR", root),
                patch.object(feed, "CSV_PATH", root / "candles.csv"),
                patch.object(feed, "LOG_PATH", root / "connections.csv"),
                patch.dict(feed.os.environ, {"HYDRA_GUEST_TOKEN": "fixture"}),
                patch.object(feed, "run_session", new_callable=AsyncMock) as session,
                patch.object(feed.asyncio, "sleep", new_callable=AsyncMock) as sleep,
            ):
                session.side_effect = [OSError("fixture: offline")] * 8 + [asyncio.CancelledError]
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(feed.main())
                self.assertEqual([call.args[0] for call in sleep.await_args_list],
                                 [1, 2, 4, 8, 16, 30, 30, 30])

    def test_only_sustained_ready_session_resets_backoff(self):
        now = 100.0
        attempts = 0

        async def fail_session(token, writer, archive, state, counters, recovering):
            nonlocal now, attempts
            self.assertIsNone(state["ready_since"])
            attempts += 1
            if attempts == 5:
                raise asyncio.CancelledError
            if attempts in (2, 3):
                state["ready_since"] = now
                now += feed.STABLE_SESSION_SECONDS - 1 if attempts == 2 else feed.STABLE_SESSION_SECONDS
            raise OSError("fixture: disconnected")

        with TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(feed, "DATA_DIR", root),
                patch.object(feed, "CSV_PATH", root / "candles.csv"),
                patch.object(feed, "LOG_PATH", root / "connections.csv"),
                patch.dict(feed.os.environ, {"HYDRA_GUEST_TOKEN": "fixture"}),
                patch.object(feed, "run_session", new=fail_session),
                patch.object(feed, "time") as clock,
                patch.object(feed.asyncio, "sleep", new_callable=AsyncMock) as sleep,
            ):
                clock.monotonic.side_effect = lambda: now
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(feed.main())
                self.assertEqual([call.args[0] for call in sleep.await_args_list],
                                 [1, 2, 1, 2])
