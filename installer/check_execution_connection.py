"""Loopback check of the actual vendored SDK, authorization and DEMO balance."""
import asyncio
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
import keyring
import pocket_option.constants
import socketio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import demo_execution_worker as worker
from hydra_demo import pocket_option_demo


async def check():
    opening_attempts = 0

    @web.middleware
    async def delay_first_handshake(request, handler):
        nonlocal opening_attempts
        if request.query.get("transport") == "websocket":
            opening_attempts += 1
            if opening_attempts == 1:
                await asyncio.sleep(12)
                return web.Response(status=503)
        return await handler(request)

    broker = socketio.AsyncServer(async_mode="aiohttp", cors_allowed_origins=["https://m.pocketoption.com"])
    app = web.Application(middlewares=[delay_first_handshake])
    broker.attach(app)
    authorized = []
    order_attempts = []
    balance_requests = []

    @broker.on("auth")
    async def authorize(sid, payload):
        assert payload["isDemo"] == 1
        authorized.append(sid)
        # Match the authorization-time snapshot. A separate refresh request
        # deliberately gets no response in this fixture.
        await broker.emit("successupdateBalance", {"isDemo": 1, "balance": "323913.56"}, to=sid)
        await broker.emit("successupdateBalance", {"isDemo": 0, "balance": "999999.00"}, to=sid)
        await broker.emit("successauth", {"id": sid}, to=sid)

    @broker.on("updateBalance")
    async def balance_request(sid, *_):
        balance_requests.append(sid)

    @broker.on("openOrder")
    async def order(sid, *_):
        order_attempts.append(sid)

    runner = web.AppRunner(app, shutdown_timeout=2)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    events = asyncio.Queue()
    observed = []

    def emit(status, **payload):
        event = (time.monotonic(), status, payload)
        observed.append(event)
        events.put_nowait(event)

    async def require(status):
        async with asyncio.timeout(20):
            while (event := await events.get())[1] != status:
                pass
            return event

    def credentials(_service, field):
        return {"session": "local-fixture", "uid": "42"}.get(field)

    port = runner.addresses[0][1]
    fixture_os = SimpleNamespace(name="nt", getenv=os.getenv)
    adapter = pocket_option_demo.PocketOptionDemoAdapter(amount=200)
    try:
        with (
            patch.object(pocket_option.constants, "Regions", SimpleNamespace(DEMO=f"http://127.0.0.1:{port}")),
            patch.object(pocket_option_demo, "os", fixture_os),
            patch.object(keyring, "get_password", side_effect=credentials),
            patch.dict(os.environ, {"HYDRA_DEMO_AUTOTRADE":"0","HYDRA_ACCOUNT_MODE":"DEMO",
                                    "HYDRA_INSTRUMENT":"EURUSD","HYDRA_ALLOW_OTC":"0"}),
            patch.object(worker, "emit", side_effect=emit),
        ):
            before = time.monotonic()
            task = asyncio.create_task(worker.maintain_connection(adapter, asyncio.Lock()))
            try:
                balance = await require("BALANCE")
                await require("READY")
                failure = next(event for event in observed if event[1] == "RECONNECTING" and "reason" in event[2])
                assert 5.5 <= failure[0] - before < 9.5, observed
                assert [event[2]["opening_timeout"] for event in observed
                        if "opening_timeout" in event[2]][:2] == [6, 10], observed
                assert balance[2] == {"mode":"DEMO","balance":"323913.56"}, observed
                assert opening_attempts == 2 and len(authorized) == 1
                assert not balance_requests and not order_attempts
                print(f"SDK: stalled handshake retried; confirmed DEMO balance in {balance[0] - before:.2f}s.")
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await adapter.disconnect()
                assert adapter._demo_balance is None and adapter._balance_at is None
    finally:
        await broker.shutdown()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(check())
