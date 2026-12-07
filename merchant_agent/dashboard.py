"""Read-only dashboard projections over runs, state, and the live event log.

These helpers are consumed by the HTTP API for polling dashboards and the SSE
stream. They never expose marketplace credentials or raw customer addresses;
run artifacts and events are already PII-redacted.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import Settings
from .events import redact
from .jsonio import read_json, to_jsonable
from .schemas import RunReport

SAFE_RUN_ID = re.compile(r"^[A-Za-z0-9._-]+$")


class DashboardService:
    def __init__(self, settings: Settings, runtime: Any) -> None:
        self.settings = settings
        self.runtime = runtime
        self.state = runtime.pipeline.state
        self.events = runtime.pipeline.events

    # -- snapshot -----------------------------------------------------------
    async def summary(self) -> dict[str, Any]:
        status = await self.runtime.status()
        latest = await self.runtime.latest_run()
        listings = await asyncio.to_thread(self.state.listings)
        approvals = await asyncio.to_thread(self.state.approvals)
        purchases = await asyncio.to_thread(self.state.purchases)
        recent_events = await asyncio.to_thread(self._recent_events, latest)

        listing_counts = Counter(item.status for item in listings)
        approval_counts = Counter("approved" if item.approved else "denied" for item in approvals)
        legal = self._legal_rows(latest)
        legal_counts = Counter(row["status"] for row in legal)

        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "service": status.get("service"),
            "version": status.get("version"),
            "mode": status.get("mode"),
            "home_jurisdiction": self.settings.home_jurisdiction,
            "currency": self.settings.currency,
            "health": {"status": "ok"},
            "scheduler": status.get("scheduler", {}),
            "poller": status.get("poller", {}),
            "marketplaces": status.get("marketplaces", []),
            "purchase_controls": status.get("purchase_controls", {}),
            "listings": {
                "total": len(listings),
                "active": listing_counts.get("Active", 0),
                "paused": listing_counts.get("Paused", 0),
                "rejected": listing_counts.get("Rejected", 0),
                "recent": [
                    item.model_dump(mode="json")
                    for item in sorted(
                        listings, key=lambda listing: listing.created_at, reverse=True
                    )[:10]
                ],
            },
            "latest_run": self._run_overview(latest),
            "orders": (
                [redact(order.model_dump(mode="json")) for order in latest.orders]
                if latest
                else []
            ),
            "receipts": (
                [receipt.model_dump(mode="json") for receipt in latest.receipts]
                if latest
                else []
            ),
            "approvals": {
                "total": len(approvals),
                "approved": approval_counts.get("approved", 0),
                "denied": approval_counts.get("denied", 0),
                "recent": [
                    item.model_dump(mode="json")
                    for item in sorted(
                        approvals, key=lambda decision: decision.decided_at, reverse=True
                    )[:10]
                ],
            },
            "purchases": {
                "total": len(purchases),
                "recent": purchases[-10:],
            },
            "exceptions": (
                [item.model_dump(mode="json") for item in latest.exceptions]
                if latest
                else []
            ),
            "legal": {
                "status_counts": dict(sorted(legal_counts.items())),
                "opportunities": legal[:20],
            },
            "events": recent_events[-20:],
        }

    # -- runs ---------------------------------------------------------------
    def run_summaries(self, limit: int = 20) -> list[dict[str, Any]]:
        paths = self._run_files()[:limit]
        summaries = []
        for path in paths:
            try:
                report = RunReport.model_validate(read_json(path))
            except Exception:
                continue
            summaries.append(self._run_overview(report))
        return summaries

    def get_run(self, run_id: str) -> RunReport:
        report = self._load_run(run_id)
        if report is None:
            raise KeyError(run_id)
        return report

    # -- resources ----------------------------------------------------------
    def listings(self) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in self.state.listings()]

    async def orders(self) -> list[dict[str, Any]]:
        latest = await self.runtime.latest_run()
        return (
            [redact(order.model_dump(mode="json")) for order in latest.orders]
            if latest
            else []
        )

    async def receipts(self) -> list[dict[str, Any]]:
        latest = await self.runtime.latest_run()
        return (
            [receipt.model_dump(mode="json") for receipt in latest.receipts]
            if latest
            else []
        )

    async def legal(self) -> dict[str, Any]:
        latest = await self.runtime.latest_run()
        rows = self._legal_rows(latest)
        counts = Counter(row["status"] for row in rows)
        return {
            "home_jurisdiction": self.settings.home_jurisdiction,
            "currency": self.settings.currency,
            "status_counts": dict(sorted(counts.items())),
            "opportunities": rows,
        }

    async def event_feed(
        self,
        *,
        run_id: str | None = None,
        limit: int = 100,
        since: str | None = None,
    ) -> list[dict[str, Any]]:
        if run_id:
            records = self._read_events(run_id)
        else:
            latest = await self.runtime.latest_run()
            records = await asyncio.to_thread(self._recent_events, latest)
        if since:
            records = [record for record in records if str(record.get("ts", "")) >= since]
        return records[-limit:]

    # -- internals ----------------------------------------------------------
    def _run_files(self) -> list[Path]:
        if not self.settings.output_dir.exists():
            return []
        return sorted(
            self.settings.output_dir.glob("*/run.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )

    def _load_run(self, run_id: str) -> RunReport | None:
        if run_id in {".", ".."} or not SAFE_RUN_ID.fullmatch(run_id):
            return None
        path = self.settings.output_dir / run_id / "run.json"
        if not path.exists():
            return None
        try:
            return RunReport.model_validate(read_json(path))
        except Exception:
            return None

    def _run_overview(self, report: RunReport | None) -> dict[str, Any] | None:
        if report is None:
            return None
        legal = self._legal_rows(report)
        return {
            "run_id": report.run_id,
            "scenario": report.scenario,
            "seed": report.seed,
            "started_at": report.started_at.isoformat(),
            "finished_at": report.finished_at.isoformat(),
            "pair": {
                "source_market": report.dossier.source_market,
                "destination_market": report.dossier.destination_market,
                "source_slug": report.dossier.source_slug,
                "destination_slug": report.dossier.destination_slug,
                "home_jurisdiction": report.dossier.home_jurisdiction,
                "currency": report.dossier.currency,
            },
            "metrics": report.metrics.model_dump(mode="json"),
            "opportunities": len(report.dossier.opportunities),
            "rejections": len(report.dossier.rejections),
            "legal": dict(
                sorted(Counter(row["status"] for row in legal).items())
            ),
        }

    def _legal_rows(self, report: RunReport | None) -> list[dict[str, Any]]:
        if report is None:
            return []
        rows = []
        for opportunity in report.dossier.opportunities:
            rows.append(
                {
                    "opportunity_id": opportunity.opportunity_id,
                    "sku": opportunity.identifiers.sku,
                    "title": opportunity.product_title,
                    "category": opportunity.category,
                    "status": opportunity.legal.status,
                    "origin_jurisdiction": opportunity.legal.origin_jurisdiction,
                    "destination_jurisdiction": opportunity.legal.destination_jurisdiction,
                    "destination_name": opportunity.legal.destination_name,
                    "cross_border": opportunity.legal.cross_border,
                    "customs_required": opportunity.legal.customs_required,
                    "responsible_person_required": opportunity.legal.responsible_person_required,
                    "requirements": opportunity.legal.requirements,
                }
            )
        return rows

    def _recent_events(self, latest: RunReport | None) -> list[dict[str, Any]]:
        records = self.events.records
        if records:
            return records
        if latest is not None:
            path = self.settings.output_dir / latest.run_id / "events.json"
            if path.exists():
                try:
                    payload = read_json(path)
                    if isinstance(payload, list):
                        return payload
                except Exception:
                    return []
        return []

    def _read_events(self, run_id: str) -> list[dict[str, Any]]:
        if run_id in {".", ".."} or not SAFE_RUN_ID.fullmatch(run_id):
            raise KeyError(run_id)
        path = self.settings.output_dir / run_id / "events.json"
        if not path.exists():
            raise KeyError(run_id)
        payload = read_json(path)
        return payload if isinstance(payload, list) else []


def sse_event(payload: dict[str, Any]) -> str:
    """Format one Server-Sent Event frame."""
    return f"event: dashboard\ndata: {json.dumps(to_jsonable(payload), separators=(',', ':'))}\n\n"
