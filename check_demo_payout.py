"""Read-only DEMO preflight: EURUSD asset, payout, quote and open positions.
This diagnostic NEVER opens a trade.
"""
from __future__ import annotations
import asyncio
import json
import os
from hydra_demo.pocket_option_demo import PocketOptionDemoAdapter

async def main() -> int:
    if os.name != "nt":
        print("ERROR: run this diagnostic on Windows.")
        return 2
    os.environ["HYDRA_ACCOUNT_MODE"] = "DEMO"
    os.environ["HYDRA_INSTRUMENT"] = "EURUSD"
    os.environ["HYDRA_ALLOW_OTC"] = "0"
    os.environ["HYDRA_DEMO_TEST_MODE"] = "1"
    adapter = PocketOptionDemoAdapter(amount=1)
    try:
        await adapter.connect()
        snapshot = None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 30
        while loop.time() < deadline:
            snapshot = await adapter.get_market_snapshot()
            if (snapshot.get("status") == "ACTIVE"
                    and snapshot.get("positions_verified") is True
                    and snapshot.get("quote_price") is not None
                    and snapshot.get("quote_age_seconds", 999999) <= 5):
                break
            await asyncio.sleep(.25)
        print("DEMO_PREFLIGHT=" + json.dumps(snapshot, ensure_ascii=False))
        print("TRADES_OPENED=0")
        if not snapshot or snapshot.get("status") != "ACTIVE":
            print("PREFLIGHT_FAILED: EURUSD inactive, OTC, invalid metadata, or broker state unverified.")
            return 3
        if snapshot.get("open_positions") != 0:
            print("PREFLIGHT_FAILED: close all existing broker positions before enabling DEMO.")
            return 4
        if snapshot.get("quote_price") is None or snapshot.get("quote_age_seconds", 999999) > 5:
            print("PREFLIGHT_FAILED: fresh EURUSD broker quote unavailable.")
            return 5
        print(f"PREFLIGHT_OK: DEMO EURUSD, non-OTC, payout {snapshot.get('payout_percent')}% recorded (minimum filter disabled for DEMO test), fresh broker quote, zero open positions.")
        return 0
    except Exception as exc:
        print(f"PREFLIGHT_FAILED: {type(exc).__name__}: {exc}")
        return 6
    finally:
        try:
            await adapter.disconnect()
        except Exception:
            pass

if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
