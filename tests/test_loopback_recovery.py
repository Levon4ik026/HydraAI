"""Offline recovery through two loopback WebSocket connections."""
import asyncio
import csv
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from guest_feed_reconnect import merge_history_candles
from hydra_data_quality import completed_window_ready, load_and_check
from hydra_demo.candle_archive import CandleArchive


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
