"""Live marketplace order poller.

Marketplaces that expose order APIs instead of reliable webhooks can be polled.
The poller is enabled only in live mode; it asks each destination adapter for
paid orders since a cursor, then routes each payload through the existing
idempotent buyer/vendor flow.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from .config import Settings
from .events import EventLog
from .orchestrator import MerchantPipeline
from .schemas import OrderPayload


class OrderPoller:
    def __init__(
        self,
        pipeline: MerchantPipeline,
        settings: Settings,
        events: EventLog,
        lock: asyncio.Lock,
    ) -> None:
        self.pipeline = pipeline
        self.settings = settings
        self.events = events
        self.lock = lock
        self.last_error: str | None = None
        self.last_summary: dict[str, Any] | None = None

    async def poll_once(
        self, *, since: datetime | None = None
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        cursor = since or (
            now - timedelta(minutes=self.settings.poller_lookback_minutes)
        )
        counts: Counter[str] = Counter()
        errors: list[str] = []

        adapters = [
            adapter
            for adapter in self.pipeline.registry.all()
            if adapter.supports_selling
        ]
        for adapter in adapters:
            try:
                orders = await asyncio.to_thread(adapter.poll_orders, cursor) or []
            except NotImplementedError as exc:
                counts["adapter_not_implemented"] += 1
                errors.append(f"{adapter.profile.slug}: {exc}")
                self.events.emit(
                    "POLLER_ADAPTER_NOT_IMPLEMENTED",
                    "poller",
                    marketplace=adapter.profile.slug,
                    detail=str(exc),
                )
                continue
            except Exception as exc:
                counts["adapter_errors"] += 1
                errors.append(f"{adapter.profile.slug}: {exc}")
                self.events.emit(
                    "POLLER_ADAPTER_ERROR",
                    "poller",
                    marketplace=adapter.profile.slug,
                    detail=str(exc),
                )
                continue

            for order in orders:
                counts["orders_received"] += 1
                await self._process(order, counts)

        summary = {
            "polled_at": now.isoformat(),
            "since": cursor.isoformat(),
            "marketplaces": len(adapters),
            "orders_received": counts["orders_received"],
            "orders_fulfilled": counts["orders_fulfilled"],
            "exceptions": counts["exceptions"],
            "adapter_errors": counts["adapter_errors"],
            "adapter_not_implemented": counts["adapter_not_implemented"],
            "errors": errors,
        }
        self.last_summary = summary
        self.last_error = errors[-1] if errors else None
        self.events.emit("POLLER_CYCLE", "poller", **summary)
        return summary

    async def _process(self, order: OrderPayload, counts: Counter[str]) -> None:
        async with self.lock:
            receipt = await asyncio.to_thread(self.pipeline.buyer.fulfill, order)
            if receipt.fulfillment_status in ("PURCHASED", "SHIPPED"):
                await asyncio.to_thread(
                    self.pipeline.vendor.upload_tracking, order, receipt
                )
                counts["orders_fulfilled"] += 1
            else:
                counts["exceptions"] += 1

    async def loop(self) -> None:
        delay = self.settings.poller_initial_delay_seconds
        if delay:
            await asyncio.sleep(delay)
        while True:
            started = datetime.now(UTC)
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                self.events.emit(
                    "POLLER_LOOP_ERROR", "poller", detail=self.last_error
                )
            elapsed = (datetime.now(UTC) - started).total_seconds()
            await asyncio.sleep(
                max(1.0, float(self.settings.poller_interval_seconds) - elapsed)
            )
