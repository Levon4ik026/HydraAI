"""Wall-clock soak test of the collector through an isolated loopback broker."""

import argparse
import base64
from io import BytesIO
from zipfile import ZipFile
import asyncio
import codecs
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

UTC = timezone.utc
PRICE = 1.085
PERIOD = 60
ENGINE_PING_SECONDS = 25
CHILD = """
import asyncio
from pathlib import Path
import sys
import guest_feed_reconnect as feed
from hydra_demo.process_lock import process_lock

feed.URL = sys.argv[1]
feed.DATA_DIR = Path(sys.argv[2])
feed.CSV_PATH = feed.DATA_DIR / 'eurusd_guest_candles.csv'
feed.LOG_PATH = feed.DATA_DIR / 'connection_log.csv'
with process_lock(feed.DATA_DIR / '.collector.lock'):
    asyncio.run(feed.main())
"""


class LoopbackMarket:
    def __init__(self):
        self.socket = None
        self.sessions = 0
        self.pongs = 0
        self.omitted_requests = 0
        self.stalled_handshakes = 0
        self.stall_next_open = False
        self.drop_next_history = False

    async def opening(self, connection, request):
        if self.stall_next_open:
            self.stall_next_open = False
            self.stalled_handshakes += 1
            await asyncio.sleep(10)

    async def session(self, socket):
        self.sessions += 1
        omit_history = self.drop_next_history
        self.drop_next_history = False
        self.socket = socket
        send_lock = asyncio.Lock()

        async def send_event(event, payload):
            async with send_lock:
                await socket.send("451-" + json.dumps([event]))
                await socket.send(json.dumps(payload).encode())

        async def stream():
            while True:
                timestamp = time.time() + 7200
                await send_event("updateStream", [["EURUSD", timestamp, PRICE]])
                await asyncio.sleep(.5)

        async def heartbeat():
            while True:
                await asyncio.sleep(ENGINE_PING_SECONDS)
                async with send_lock:
                    await socket.send("2")

        tasks = []
        try:
            await socket.send('0{"pingInterval":25000,"pingTimeout":20000}')
            assert await socket.recv() == "40"
            await socket.send("40")
            event, _ = json.loads((await socket.recv())[2:])
            assert event == "auth"
            await send_event("successauth", {})
            await send_event("updateAssets", [])
            event, _ = json.loads((await socket.recv())[2:])
            assert event == "changeSymbol"
            now = int(time.time()) // 60 * 60
            await send_event("updateHistoryNewFast", {
                "asset": "EURUSD", "period": 60,
                "candles": [[stamp + 7200, PRICE, 1.09, 1.09, PRICE]
                            for stamp in range(now - 98 * 60, now, 60)],
            })
            tasks = [asyncio.create_task(stream()), asyncio.create_task(heartbeat())]
            requests = 0
            async for message in socket:
                if message == "3":
                    self.pongs += 1
                    continue
                event, request = json.loads(message[2:])
                assert event == "loadHistoryPeriod"
                assert request["asset"] == "EURUSD" and request["period"] == 60
                requests += 1
                if omit_history and requests == 1:
                    # Still send ticks and heartbeat, but lose this exact page.
                    # The collector must recover itself without a manual start.
                    self.omitted_requests += 1
                    continue
                end = int(request["time"]) // 60 * 60
                closed = int(time.time()) // 60 * 60 - 60
                end = min(end, closed)
                count = int(request["offset"]) // 60
                data = [dict(time=stamp, open=PRICE, close=PRICE, high=PRICE, low=PRICE)
                        for stamp in range(end - (count - 1) * 60, end + 1, 60)]
                await send_event("loadHistoryPeriodFast", {"asset":"EURUSD", "period":60, "data":data})
        except ConnectionClosed:
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def seed(root):
    now = int(time.time()) // 60 * 60
    candles = root / "eurusd_guest_candles.csv"
    journal = root / "candle_revision_log.csv"
    with candles.open("w", encoding="utf-8-sig", newline="") as stream, journal.open(
        "w", encoding="utf-8", newline=""
    ) as revision_stream:
        writer = csv.writer(stream)
        writer.writerow(("datetime_utc","open","high","low","close"))
        revisions = csv.writer(revision_stream)
        revisions.writerow(("datetime_utc","field","old_value","server_value"))
        for index in range(310, 0, -1):
            stamp = datetime.fromtimestamp(now - index * 60, UTC).isoformat()
            if index <= 113:
                revisions.writerow((stamp,"close","1.09",str(PRICE)))
                writer.writerow(("\ufeff" + stamp if index == 1 else stamp, PRICE,1.09,PRICE,1.09))
            else:
                writer.writerow((stamp,PRICE,PRICE,PRICE,PRICE))


async def run(project, log_path, before, steady, timeout):
    market = LoopbackMarket()
    events = asyncio.Queue()
    observations = {"ticks": 0, "last_tick": None, "fatal": None, "status": None, "ready": 0, "disconnects": []}
    async def read(proc, log):
        async for line in proc.stdout:
            text = line.decode(errors="replace").strip()
            log.write(f"{datetime.now(UTC).isoformat()} {text}\n")
            log.flush()
            if text.startswith("HYDRA_STATUS|"):
                status = json.loads(text.split("|", 1)[1])
                observations["status"] = status["status"]
                if status["status"] == "CONNECTED":
                    observations["ready"] += 1
                elif status["status"] == "DISCONNECTED":
                    observations["disconnects"].append(status["details"])
                print(f"{time.monotonic() - started:.1f}s {status['status']} {status['details']}", flush=True)
                events.put_nowait(status)
            elif text.startswith("HYDRA_TICK|"):
                observations["ticks"] += 1
                observations["last_tick"] = datetime.fromisoformat(json.loads(text.split("|", 1)[1])["time"])
            elif "FATAL ERROR" in text or "Traceback" in text:
                observations["fatal"] = text

    async def next_status(expected, wait, details_contains=""):
        async def receive():
            while True:
                event = await events.get()
                if event["status"] == expected and details_contains in event["details"]:
                    return event
        return await asyncio.wait_for(receive(), wait)

    started = time.monotonic()
    with tempfile.TemporaryDirectory() as working, log_path.open("w", encoding="utf-8") as log:
        root = Path(working)
        seed(root)
        marker = root / "session.json"
        async with serve(market.session, "127.0.0.1", 0, process_request=market.opening) as listener:
            port = listener.sockets[0].getsockname()[1]
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-u", "-c", CHILD, f"ws://127.0.0.1:{port}", str(root),
                cwd=project, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ,"HYDRA_GUEST_TOKEN":"loopback-fixture",
                     "HYDRA_V7_FEED_MARKER":str(marker),"NO_PROXY":"127.0.0.1,localhost",
                     "no_proxy":"127.0.0.1,localhost","HYDRA_DEMO_AUTOTRADE":"0"},
            )
            reader = asyncio.create_task(read(child, log))
            try:
                await next_status("CONNECTED", 35)
                assert market.sessions == 1
                assert len(list(root.glob("*.csv.bak"))) == 1
                with (root/"candle_revision_log.csv").open(newline="", encoding="utf-8") as stream:
                    audit = list(csv.DictReader(stream))
                assert len({row["datetime_utc"] for row in audit if row["confirmed_value"]}) == 113
                await asyncio.sleep(before)
                assert observations["status"] == "CONNECTED" and child.returncode is None, observations
                if before >= 65:
                    assert observations["ticks"] > 0, observations
                dropped_at = time.monotonic()
                market.socket.transport.abort()
                await next_status("DISCONNECTED", 8)
                await next_status("CONNECTED", 5)
                normal_recovery = time.monotonic() - dropped_at
                assert market.sessions == 2
                print(f"Normal reconnect and archive revalidation: {normal_recovery:.2f}s", flush=True)

                market.stall_next_open = True
                market.drop_next_history = True
                dropped_at = time.monotonic()
                market.socket.transport.abort()
                await next_status("DISCONNECTED", 8)
                await next_status("CONNECTED", timeout)
                delayed_recovery = time.monotonic() - dropped_at
                assert market.stalled_handshakes == 1 and market.omitted_requests == 1
                assert market.sessions == 4, observations
                assert any("opening handshake" in cause for cause in observations["disconnects"])
                assert any("history page missing after" in cause for cause in observations["disconnects"])

                await next_status("CONNECTING", 68, "Missing closed M1 candle")
                await next_status("CONNECTED", 8)
                assert market.sessions == 4
                ready_count = observations["ready"]
                ticks = observations["ticks"]
                pongs = market.pongs
                connected_since = time.monotonic()
                print("Partial minute recovered from history; beginning ten uninterrupted minutes.", flush=True)
                while time.monotonic() < connected_since + steady:
                    await asyncio.sleep(min(5, max(0, connected_since + steady - time.monotonic())))
                    assert (observations["status"] == "CONNECTED" and observations["ready"] == ready_count
                            and not observations["fatal"] and child.returncode is None), observations
                    elapsed = time.monotonic() - connected_since
                    if elapsed >= 65:
                        assert observations["last_tick"] is not None, observations
                        assert (datetime.now(UTC) - observations["last_tick"]).total_seconds() < 5, observations

                if steady >= 120:
                    assert observations["ticks"] - ticks >= int(steady) - 70, observations
                    assert market.pongs - pongs >= int(steady) // ENGINE_PING_SECONDS - 2
                    csv_data = (root / "eurusd_guest_candles.csv").read_bytes()
                    assert codecs.BOM_UTF8 not in csv_data.removeprefix(codecs.BOM_UTF8)
                    with (root / "eurusd_guest_candles.csv").open(encoding="utf-8-sig",newline="") as stream:
                        candles = list(csv.DictReader(stream))
                    frames = [datetime.fromisoformat(row["datetime_utc"]) for row in candles[-275:]]
                    assert len(frames) == 275 and all((b-a).total_seconds()==60 for a,b in zip(frames,frames[1:]))
                    assert 0 < (datetime.now(UTC) - frames[-1]).total_seconds() < 125
                    assert json.loads(marker.read_text())["status"] == "CONNECTED"

                print(json.dumps({"stable_after_reconnect_seconds":round(time.monotonic()-connected_since,2),
                                  "wall_seconds":round(time.monotonic()-started,2),
                                  "sessions":market.sessions,"accepted_ticks_after_reconnect":observations["ticks"]-ticks,
                                  "normal_recovery_seconds":round(normal_recovery,2),
                                  "recovery_with_handshake_and_history_timeout_seconds":round(delayed_recovery,2),
                                  "pongs_after_reconnect":market.pongs-pongs,
                                  "omitted_history_responses":market.omitted_requests}), flush=True)
            finally:
                if child.returncode is None:
                    child.terminate()
                    await child.wait()
                await reader


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    input_path = parser.add_mutually_exclusive_group(required=True)
    input_path.add_argument("--project", type=Path)
    input_path.add_argument("--setup-cmd", type=Path)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--before", type=float, default=70)
    parser.add_argument("--steady", type=float, default=600)
    parser.add_argument("--reconnect-timeout", type=float, default=75)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as installed:
        project = args.project
        if args.setup_cmd:
            raw = args.setup_cmd.read_bytes().split(b"\r\n::HYDRA_ARCHIVE\r\n", 1)[1]
            project = Path(installed)
            with ZipFile(BytesIO(base64.b64decode(b"".join(raw.splitlines()), validate=True))) as pack:
                for name in pack.namelist():
                    if name.startswith("payload/"):
                        path = project / name.removeprefix("payload/")
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(pack.read(name))
        asyncio.run(run(project.resolve(), args.log, args.before, args.steady, args.reconnect_timeout))
