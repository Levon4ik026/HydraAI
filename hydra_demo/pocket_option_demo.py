"""Pocket Option DEMO adapter based on the user's successful order test.

Fail-closed: DEMO + EURUSD only, no OTC, no REAL mode, no automatic retries.
The adapter uses MemoryDealsStorage(client), exactly as in hydra_demo_order_test.py.
"""
from __future__ import annotations

import asyncio
import os
import math
from datetime import datetime, timezone
from decimal import Decimal

SERVICE = "HydraAI-PocketOption-DEMO"
MAX_ENTRY_PRICE_DEVIATION = Decimal("0.00020")


class DemoAdapterError(RuntimeError):
    pass


class PocketOptionDemoAdapter:
    def __init__(self, amount: int = 1):
        if isinstance(amount, bool) or int(amount) != amount or amount <= 0:
            raise ValueError("DEMO stake must be a positive whole number")
        self.amount = int(amount)
        self.client = None
        self.storage = None
        self.assets = None
        self._asset_update_at = None
        self._connected = False
        self._position_unresolved = False
        self._opened_snapshot_seen = False
        self._quote_price = None
        self._quote_at = None
        self._order_lock = asyncio.Lock()
        self.on_deal_opened = None
        self._demo_balance = None
        self._balance_at = None
        self._balance_event = asyncio.Event()

    @property
    def connected(self):
        return self._connected and self.client is not None and self.client.is_authorized

    async def connect(self, *, opening_timeout=20):
        if os.name != "nt":
            raise DemoAdapterError("DEMO adapter is supported only on Windows")

        if os.getenv("HYDRA_ACCOUNT_MODE", "DEMO").upper() != "DEMO":
            raise DemoAdapterError("REAL account mode is rejected")
        if os.getenv("HYDRA_INSTRUMENT", "EURUSD").upper() != "EURUSD":
            raise DemoAdapterError("only EURUSD is allowed")
        if os.getenv("HYDRA_ALLOW_OTC", "0") != "0":
            raise DemoAdapterError("OTC is prohibited")

        try:
            import keyring
            from pocket_option import PocketOptionClient
            from pocket_option.constants import Regions
            from pocket_option.middlewares import MakeJsonOnMiddleware, FixTypesMiddleware
            from pocket_option.models import AuthorizationData, Asset
            from pocket_option.contrib.deals import MemoryDealsStorage
            from pocket_option.contrib.assets import MemoryAssetsStorage
        except Exception as exc:
            raise DemoAdapterError(f"Pocket Option SDK/dependencies unavailable: {type(exc).__name__}: {exc}") from exc

        session = keyring.get_password(SERVICE, "session")
        uid_text = keyring.get_password(SERVICE, "uid")
        if not session or not uid_text:
            raise DemoAdapterError("DEMO credentials not found in Windows Credential Manager")
        try:
            uid = int(uid_text)
        except (TypeError, ValueError) as exc:
            raise DemoAdapterError("stored DEMO UID is invalid") from exc
        if uid <= 0:
            raise DemoAdapterError("stored DEMO UID must be positive")

        self._clear_balance()
        authorization = AuthorizationData(
            session=session,
            is_demo=1,
            uid=uid,
            platform=2,
            is_fast_history=True,
            is_optimized=True,
        )
        client = PocketOptionClient(
            middlewares=[MakeJsonOnMiddleware(), FixTypesMiddleware()],
            reconnection=False,
            logger=False,
            handle_sigint=False,
            request_timeout=opening_timeout,
        )

        async def on_connect():
            await client.emit.auth(authorization)

        async def on_disconnect(_reason=None):
            self._connected = False
            self._clear_balance()

        async def on_balance_update(event):
            if getattr(event, "is_demo", None) not in (1, True):
                return
            try:
                balance = Decimal(str(event.balance))
                if balance.is_finite() and balance >= 0:
                    self._demo_balance = balance
                    self._balance_at = datetime.now(timezone.utc)
                    self._balance_event.set()
            except (ArithmeticError, ValueError, AttributeError):
                return

        client.on.balance_success_update(on_balance_update)
        client.on.connect(on_connect)
        client.on.disconnect(on_disconnect)
        assets = MemoryAssetsStorage(client)

        async def on_assets_update(_items):
            self._asset_update_at = datetime.now(timezone.utc)

        async def on_price_update(items):
            for quote in items:
                if getattr(quote, "asset", None) == Asset.EURUSD:
                    try:
                        value = Decimal(str(quote.value))
                        if value.is_finite() and value > 0:
                            self._quote_price = value
                            self._quote_at = datetime.now(timezone.utc)
                    except Exception:
                        continue

        client.on.assets_update(on_assets_update)
        client.on.update_close_value(on_price_update)
        # Subscribe to deal events BEFORE connecting so the initial broker
        # update_opened_deals snapshot cannot be missed.
        storage = MemoryDealsStorage(client)
        async def on_opened_snapshot(_items):
            self._opened_snapshot_seen = True
        client.on.deals_update_opened(on_opened_snapshot)
        try:
            async with asyncio.timeout(opening_timeout):
                await client.connect(url=Regions.DEMO, wait=True, wait_timeout=min(10, opening_timeout), retry=False)
            await client.wait_for_authorization(timeout=30)
            if not client.is_authorized:
                raise DemoAdapterError("DEMO authorization was not confirmed")
            await client.emit.subscribe_to_asset(Asset.EURUSD)
        except (Exception, asyncio.CancelledError):
            try:
                await asyncio.wait_for(client.disconnect(), timeout=3)
            except Exception:
                pass
            self._clear_balance()
            raise

        self.client = client
        self.storage = storage
        self.assets = assets
        self._connected = True
        return True

    def _clear_balance(self):
        self._demo_balance = None
        self._balance_at = None
        self._balance_event.clear()

    async def get_demo_balance(self, timeout=10):
        if not self._connected or self.client is None:
            raise DemoAdapterError("DEMO adapter is not connected")
        if not self.client.is_authorized:
            raise DemoAdapterError("DEMO authorization not confirmed")

        now = datetime.now(timezone.utc)
        if self._demo_balance is not None and self._balance_at is not None:
            age = (now - self._balance_at).total_seconds()
            if 0 <= age < 5:
                return self._demo_balance

        self._balance_event.clear()
        await self.client.emit.update_balance()

        try:
            await asyncio.wait_for(
                self._balance_event.wait(), timeout=timeout
            )
        except asyncio.TimeoutError as exc:
            raise DemoAdapterError(
                "DEMO balance confirmation timeout"
            ) from exc

        return self._demo_balance

    async def get_market_snapshot(self):
        """Return broker metadata only when updateAssets was observed recently."""
        from pocket_option.models import Asset
        if not self.connected or self.assets is None:
            return {"status": "DISCONNECTED", "reason": "adapter is not connected"}
        if self._asset_update_at is None:
            return {"status": "UNKNOWN", "reason": "no updateAssets event received"}
        now = datetime.now(timezone.utc)
        age = (now - self._asset_update_at).total_seconds()
        if age < -2 or age > 45:
            return {"status": "STALE", "reason": f"asset metadata age {age:.1f}s"}
        item = await self.assets.get_asset(assset=Asset.EURUSD)
        if item is None:
            return {"status": "UNKNOWN", "reason": "EURUSD missing from updateAssets"}
        try:
            payout_percent = int(item.payout)
            timeframes = sorted({int(x.time) for x in (item.timeframes or [])})
        except (TypeError, ValueError, AttributeError) as exc:
            return {"status": "UNKNOWN", "reason": f"invalid EURUSD metadata: {exc}"}
        identity_ok = getattr(item, "asset", None) == Asset.EURUSD
        is_otc = bool(getattr(item, "is_otc", True))
        active = bool(getattr(item, "active", False))
        if not identity_ok or is_otc:
            status, reason = "REJECTED", "asset identity mismatch or OTC instrument"
        elif not active:
            status, reason = "MARKET_CLOSED", "EURUSD is currently inactive"
        elif payout_percent < 0 or payout_percent > 100:
            status, reason = "REJECTED", "invalid payout percentage"
        elif os.getenv("HYDRA_DEMO_TEST_MODE") == "1":
            status, reason = "ACTIVE", f"DEMO_TEST_MODE: payout {payout_percent}% recorded; minimum payout filter disabled"
        elif payout_percent < 92:
            status, reason = "LOW_PAYOUT", f"live payout {payout_percent}% is below 92%"
        else:
            status, reason = "ACTIVE", "live EURUSD metadata passed"
        quote_age = None
        quote_price = None
        if self._quote_at is not None and self._quote_price is not None:
            quote_age = (now - self._quote_at).total_seconds()
            if -2 <= quote_age <= 5:
                quote_price = float(self._quote_price)
        open_positions = None
        positions_verified = False
        if self._opened_snapshot_seen and self.storage is not None:
            try:
                from pocket_option.q_expression import Q
                open_positions = len(list(await self.storage.get_deals(query=Q.field("closed", "eq", False))))
                positions_verified = True
            except Exception:
                open_positions = None
                positions_verified = False
        return {
            "status": status if positions_verified else "UNKNOWN",
            "reason": reason if positions_verified else "broker open-position snapshot not confirmed",
            "symbol": "EURUSD",
            "active": active, "is_otc": is_otc,
            "open_positions": open_positions, "positions_verified": positions_verified,
            "quote_price": quote_price, "quote_age_seconds": quote_age,
            "payout_percent": payout_percent, "payout_ratio": payout_percent / 100.0,
            "demo_test_mode": os.getenv("HYDRA_DEMO_TEST_MODE") == "1",
            "timeframes_seconds": timeframes, "metadata_age_seconds": round(age, 2),
            "updated_at": self._asset_update_at.isoformat(),
        }

    async def open_and_wait(self, direction: str, expiry_minutes: int, payout: float | None = None,
                            expected_price: float | Decimal | None = None):
        if os.getenv("HYDRA_DEMO_AUTOTRADE") != "1":
            raise DemoAdapterError("orders disabled: explicit HYDRA_DEMO_AUTOTRADE=1 is required")
        if not self.connected or self.storage is None:
            raise DemoAdapterError("adapter is not connected")
        if direction not in {"CALL", "PUT"}:
            raise DemoAdapterError("direction must be CALL or PUT")
        if type(expiry_minutes) is not int or not 1 <= expiry_minutes <= 60:
            raise DemoAdapterError("expiry must be a whole number from 1 to 60 minutes")
        snapshot = await self.get_market_snapshot()
        if snapshot.get("status") != "ACTIVE":
            raise DemoAdapterError(f"live market gate rejected order: {snapshot.get('status')} / {snapshot.get('reason')}")
        if snapshot.get("positions_verified") is not True or snapshot.get("open_positions") != 0:
            raise DemoAdapterError("broker has not confirmed zero open positions")
        if snapshot.get("quote_price") is None or snapshot.get("quote_age_seconds", 999999) > 5:
            raise DemoAdapterError("fresh EURUSD broker quote is not available")
        if expected_price is not None:
            try:
                expected = Decimal(str(expected_price))
                quote = Decimal(str(snapshot["quote_price"]))
                if not expected.is_finite() or expected <= 0 or abs(expected - quote) > MAX_ENTRY_PRICE_DEVIATION:
                    raise DemoAdapterError("signal entry price no longer matches the fresh broker quote within 2 pips")
            except (ArithmeticError, ValueError) as exc:
                raise DemoAdapterError("signal entry price is invalid") from exc
        payout = Decimal(str(snapshot["payout_ratio"]))
        test_mode = os.getenv("HYDRA_DEMO_TEST_MODE") == "1"
        if payout < Decimal("0") or payout > Decimal("1"):
            raise DemoAdapterError("actual live payout is invalid")
        if payout < Decimal("0.92") and not test_mode:
            raise DemoAdapterError("actual live payout is below 92%; DEMO_TEST_MODE is not enabled")
        if expiry_minutes * 60 not in snapshot.get("timeframes_seconds", []):
            raise DemoAdapterError(
                f"expiry {expiry_minutes * 60}s is not offered by EURUSD; "
                f"available={snapshot.get('timeframes_seconds', [])}"
            )

        async with self._order_lock:
            if self._position_unresolved:
                raise DemoAdapterError("previous trade unresolved; one-position lock remains engaged")

            from pocket_option.models import Asset, DealAction
            action = DealAction.CALL if direction == "CALL" else DealAction.PUT
            # Set before submit. A timeout can mean the server accepted the order;
            # never retry blindly and never release the lock without confirmed close.
            self._position_unresolved = True
            try:
                deal = await self.storage.open_deal(
                    asset=Asset.EURUSD,
                    amount=self.amount,
                    action=action,
                    time=expiry_minutes * 60,
                    is_demo=1,
                )
            except Exception as exc:
                raise DemoAdapterError(
                    "order submission failed or was ambiguous; automatic retry is prohibited; "
                    "check Pocket Option trade history manually"
                ) from exc

            if getattr(deal, "is_demo", None) not in (1, True):
                raise DemoAdapterError("broker response did not confirm DEMO mode; lock remains engaged")
            if getattr(deal, "asset", None) not in (Asset.EURUSD, "EURUSD"):
                raise DemoAdapterError("broker response asset mismatch; lock remains engaged")
            expected_action = DealAction.CALL if direction == "CALL" else DealAction.PUT
            if getattr(deal, "command", None) not in (expected_action.as_command, expected_action):
                raise DemoAdapterError("broker response direction mismatch; lock remains engaged")
            if Decimal(str(getattr(deal, "amount", "0"))) != Decimal(str(self.amount)):
                raise DemoAdapterError("broker response stake mismatch; lock remains engaged")
            try:
                open_price = Decimal(str(getattr(deal, "open_price", "0")))
                open_timestamp = float(getattr(deal, "open_timestamp", 0))
                if not open_price.is_finite() or open_price <= 0 or not math.isfinite(open_timestamp) or open_timestamp <= 0:
                    raise ValueError("invalid open price/timestamp")
            except Exception as exc:
                raise DemoAdapterError("broker response lacks a valid actual open price/timestamp; lock remains engaged") from exc

            broker_expiry = None

            try:
                close_time = deal.close_time
                if close_time.tzinfo is not None:
                    value = close_time.timestamp()
                    if math.isfinite(value) and value > open_timestamp:
                        broker_expiry = value
            except (AttributeError, ValueError, OverflowError, OSError):
                pass

            broker_payout = None

            try:
                value = Decimal(str(deal.percent_profit))
                if value.is_finite() and 0 <= value <= 100:
                    broker_payout = value
            except (ArithmeticError, ValueError, AttributeError):
                pass

            if self.on_deal_opened is not None:
                self.on_deal_opened({
                    "deal_id": str(getattr(deal, "id", "")),
                    "symbol": "EURUSD",
                    "mode": "DEMO",
                    "direction": direction,
                    "amount": self.amount,
                    "open_price": str(open_price),
                    "open_timestamp": open_timestamp,
                    "expiry_minutes": expiry_minutes,
                    "estimated_expiry_timestamp": (
                        broker_expiry
                        if broker_expiry is not None
                        else open_timestamp + expiry_minutes * 60
                    ),
                    "expiry_source": (
                        "broker" if broker_expiry is not None
                        else "estimated"
                    ),
                    "payout_percent": float(
                        broker_payout if broker_payout is not None
                        else payout * 100
                    ),
                    "payout_source": (
                        "broker_deal" if broker_payout is not None
                        else "market_snapshot"
                    ),
                    "potential_profit": str(
                        Decimal(str(self.amount)) * (
                            broker_payout / Decimal("100")
                            if broker_payout is not None
                            else payout
                        )
                    ),
                    "currency": str(getattr(deal, "currency", "")),
                })

            try:
                result = await self.storage.check_deal_result(
                    wait_time=expiry_minutes * 60 + 120,
                    deal=deal,
                )
            except Exception as exc:
                raise DemoAdapterError(
                    f"trade {getattr(deal, 'id', 'unknown')} was accepted but closure is unconfirmed; "
                    "lock remains engaged"
                ) from exc

            # check_deal_result() returns the closed deal according to SDK contract.
            if getattr(result, "close_timestamp", None) is None:
                raise DemoAdapterError(
                    "closed deal has no close_timestamp; closure is not confirmed; lock remains engaged"
                )

            if getattr(result, "id", None) != getattr(deal, "id", None):
                raise DemoAdapterError(
                    "returned deal ID mismatch; lock remains engaged"
                )

            if getattr(result, "is_demo", None) not in (1, True):
                raise DemoAdapterError(
                    "closed deal is not confirmed as DEMO; lock remains engaged"
                )

            if getattr(result, "asset", None) not in (Asset.EURUSD, "EURUSD"):
                raise DemoAdapterError(
                    "closed deal asset mismatch; lock remains engaged"
                )
            try:
                close_price = Decimal(str(getattr(result, "close_price", "0")))
                profit_value = Decimal(str(getattr(result, "profit", "NaN")))
                if not close_price.is_finite() or close_price <= 0 or not profit_value.is_finite():
                    raise ValueError("invalid close price/profit")
            except Exception as exc:
                raise DemoAdapterError("closed deal lacks valid close price/profit; lock remains engaged") from exc

            self._position_unresolved = False
            return {
                "deal_id": str(getattr(deal, "id", "")),
                "direction": direction,
                "asset": "EURUSD",
                "amount": self.amount,
                "is_demo": True,
                "closed": True,
                "profit": str(getattr(result, "profit", "")),
                "percent_profit": float(result.percent_profit),
                "percent_loss": float(result.percent_loss),
                "currency": str(result.currency),
                "close_timestamp": float(result.close_timestamp),
                "open_price": str(getattr(deal, "open_price", "")),
                "close_price": str(getattr(result, "close_price", "")),
                "open_timestamp": float(getattr(deal, "open_timestamp", 0)),
            }

    async def disconnect(self):
        if self.client is not None:
            await self.client.disconnect()
        self._connected = False
        self._clear_balance()
        self.client = None
        self.storage = None
        self.assets = None
        self._asset_update_at = None
        self._opened_snapshot_seen = False
        self._quote_price = None
        self._quote_at = None

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *_):
        await self.disconnect()