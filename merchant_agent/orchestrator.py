"""Pipeline orchestration: Scout -> Merchandiser -> Vendor -> Buyer.

The orchestrator owns wiring (adapters, approvals, durable state) but no
domain rules; each agent remains independently testable. ``run`` executes a
complete simulation and writes a self-contained artifact directory.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from .adapters.registry import AdapterRegistry
from .agents import BuyerAgent, MarketScoutAgent, MerchandiserAgent, PublishResult, VendorAgent
from .config import Settings
from .copywriting import Copywriter
from .errors import LiveModeUnavailable, MerchantAgentError
from .events import EventLog, redact
from .hitl import ApprovalGate
from .jsonio import to_jsonable, write_json
from .llm import build_copywriter
from .money import format_money, money
from .schemas import (
    ApprovalDecision,
    ArbitrageDossier,
    DiscoveryReport,
    ExceptionRecord,
    FulfillmentReceipt,
    Listing,
    MarketPair,
    OrderPayload,
    RunMetrics,
    RunReport,
    SyncEvent,
)
from .state import StateStore

SCENARIOS = ("happy", "price_spike", "stockout")


class MerchantPipeline:
    def __init__(
        self,
        settings: Settings,
        *,
        registry: AdapterRegistry | None = None,
        events: EventLog | None = None,
        state: StateStore | None = None,
        gate: ApprovalGate | None = None,
        approver: Callable | None = None,
        copywriter: Copywriter | None = None,
    ) -> None:
        self.settings = settings
        self.registry = registry or AdapterRegistry(settings)
        self.events = events or EventLog(settings.data_dir / "events.jsonl")
        self.state = state or StateStore(settings.state_dir)
        self.gate = gate or ApprovalGate.from_settings(
            settings, self.events, state=self.state, approver=approver
        )
        selected_copywriter = copywriter or build_copywriter(settings)
        self.scout = MarketScoutAgent(settings, self.registry, self.events)
        self.merchandiser = MerchandiserAgent(settings, self.registry, self.events)
        self.vendor = VendorAgent(
            settings,
            self.registry,
            self.events,
            self.gate,
            self.state,
            selected_copywriter,
        )
        self.buyer = BuyerAgent(settings, self.registry, self.events, self.gate, self.state)

    # -- stages -------------------------------------------------------------
    def discover(
        self,
        regions: list[str] | None = None,
        categories: list[str] | None = None,
    ) -> DiscoveryReport:
        return self.scout.discover(regions, categories)

    def merchandise(
        self,
        pair: MarketPair,
        categories: list[str] | None = None,
    ) -> ArbitrageDossier:
        return self.merchandiser.build_dossier(pair, categories)

    def publish(self, dossier: ArbitrageDossier) -> PublishResult:
        return self.vendor.publish(dossier)

    def create_simulated_orders(
        self,
        listings: list[Listing],
        count: int,
        *,
        order_prefix: str = "SIM-ORD-",
    ) -> list[OrderPayload]:
        if count <= 0 or not listings:
            return []
        world = self.registry.require_world()
        rng = random.Random(self.settings.simulation_seed)
        weights = [max(1, listing.benchmark_monthly_sales) for listing in listings]
        orders: list[OrderPayload] = []
        for index in range(count):
            listing = rng.choices(listings, weights=weights, k=1)[0]
            customer = world.customers[index % len(world.customers)]
            orders.append(
                self.vendor.capture_order(
                    listing,
                    f"{order_prefix}{index + 1:05d}",
                    customer,
                )
            )
        return orders

    def apply_scenario(self, scenario: str, orders: list[OrderPayload]) -> None:
        if scenario in ("happy", "none") or not orders:
            return
        world = self.registry.require_world()
        target = orders[0]
        if scenario == "price_spike":
            new_price = world.apply_price_shock(
                target.source_sku, target.source_market, Decimal("3")
            )
            detail = {"price": new_price}
        elif scenario == "stockout":
            world.set_stock(target.source_sku, target.source_market, 0)
            detail = {"stock": 0}
        else:
            raise ValueError(f"unknown scenario: {scenario}")
        self.events.emit(
            "SCENARIO_APPLIED",
            "simulation",
            scenario=scenario,
            sku=target.source_sku,
            market=target.source_market,
            **detail,
        )

    def sync(self, listings: list[Listing]) -> list[SyncEvent]:
        return self.vendor.sync_listings(listings)

    # -- full run -----------------------------------------------------------
    def run(
        self,
        *,
        regions: list[str] | None = None,
        categories: list[str] | None = None,
        order_count: int = 3,
        scenario: str = "happy",
        output_dir: Path | str | None = None,
    ) -> RunReport:
        if self.settings.mode != "simulation":
            raise LiveModeUnavailable(
                "The full scheduled pipeline is simulation-only. In live mode use "
                "the agent/API endpoints with real marketplace orders."
            )
        if scenario not in SCENARIOS:
            raise ValueError(f"scenario must be one of {SCENARIOS}, got {scenario}")
        started_at = datetime.now(UTC)
        run_token = uuid4().hex[:6]
        run_id = f"sim-{started_at:%Y%m%dT%H%M%S}-{run_token}-s{self.settings.simulation_seed}"
        target_dir = Path(output_dir) if output_dir else self.settings.output_dir / run_id
        target_dir.mkdir(parents=True, exist_ok=True)
        self.events.emit("RUN_STARTED", "orchestrator", run_id=run_id, scenario=scenario)
        approval_offset = len(self.gate.decisions)
        event_offset = len(self.events.records)

        discovery = self.discover(regions, categories)
        if not discovery.market_pairs:
            raise MerchantAgentError("no compatible market pairs were found")
        pair = discovery.market_pairs[0]
        dossier = self.merchandise(pair, categories)

        published = self.publish(dossier)
        orders = self.create_simulated_orders(
            published.listings,
            order_count,
            order_prefix=f"SIM-{run_token.upper()}-",
        )
        self.apply_scenario(scenario, orders)

        receipts: list[FulfillmentReceipt] = []
        exceptions: list[ExceptionRecord] = []
        for order in orders:
            receipt = self.buyer.fulfill(order)
            receipts.append(receipt)
            if receipt.fulfillment_status == "EXCEPTION_HALTED":
                exceptions.append(
                    ExceptionRecord(
                        destination_order_id=order.destination_order_id,
                        reason=receipt.exception_reason or "UNKNOWN",
                        detail=receipt.exception_detail or "",
                        at=receipt.fulfilled_at,
                    )
                )
            else:
                self.vendor.upload_tracking(order, receipt)

        sync_events = self.sync(published.listings)
        final_listings = self._final_listings(published.listings)
        finished_at = datetime.now(UTC)
        approvals = self.gate.decisions[approval_offset:]
        approvals_requested = sum(
            1
            for record in self.events.records[event_offset:]
            if record["event"] == "APPROVAL_REQUIRED"
        )
        metrics = self._metrics(
            discovery=discovery,
            dossier=dossier,
            published=published,
            orders=orders,
            receipts=receipts,
            exceptions=exceptions,
            approvals=approvals,
            approvals_requested=approvals_requested,
        )
        report = RunReport(
            run_id=run_id,
            mode=self.settings.mode,
            scenario=scenario,
            seed=self.settings.simulation_seed,
            started_at=started_at,
            finished_at=finished_at,
            output_dir=str(target_dir),
            discovery=discovery,
            dossier=dossier,
            listings=final_listings,
            orders=orders,
            receipts=receipts,
            sync_events=sync_events,
            approvals=approvals,
            exceptions=exceptions,
            metrics=metrics,
        )
        self._write_artifacts(target_dir, report)
        self.events.emit(
            "RUN_COMPLETED",
            "orchestrator",
            run_id=run_id,
            fulfilled=metrics.orders_fulfilled,
            exceptions=metrics.exceptions,
            net_profit=metrics.net_profit,
        )
        return report

    # -- internals ----------------------------------------------------------
    def _final_listings(self, published: list[Listing]) -> list[Listing]:
        ids = {listing.destination_listing_id for listing in published}
        return [
            listing for listing in self.state.listings() if listing.destination_listing_id in ids
        ]

    def _metrics(
        self,
        *,
        discovery: DiscoveryReport,
        dossier: ArbitrageDossier,
        published: PublishResult,
        orders: list[OrderPayload],
        receipts: list[FulfillmentReceipt],
        exceptions: list[ExceptionRecord],
        approvals: list[ApprovalDecision],
        approvals_requested: int,
    ) -> RunMetrics:
        listing_by_id = {
            listing.destination_listing_id: listing
            for listing in published.listings
        }
        revenue = Decimal("0")
        cost = Decimal("0")
        fulfilled = 0
        for order, receipt in zip(orders, receipts, strict=True):
            if receipt.fulfillment_status in ("PURCHASED", "SHIPPED"):
                fulfilled += 1
                listing = listing_by_id.get(order.destination_listing_id)
                if listing is not None:
                    revenue += listing.listed_price * order.quantity
                if receipt.source_order_details is not None:
                    cost += receipt.source_order_details.actual_total_paid
        roi_values = [
            opportunity.unit_economics.roi_percentage
            for opportunity in dossier.opportunities
        ]
        average_roi = (
            sum(roi_values, Decimal("0")) / len(roi_values) if roi_values else Decimal("0")
        )
        denied = sum(1 for decision in approvals if not decision.approved)
        return RunMetrics(
            markets_evaluated=len(discovery.recommended_markets),
            pairs_proposed=len(discovery.market_pairs),
            opportunities_found=len(dossier.opportunities),
            opportunities_rejected=len(dossier.rejections),
            listings_published=len(published.listings),
            listings_blocked=len(published.blocked),
            orders_received=len(orders),
            orders_fulfilled=fulfilled,
            exceptions=len(exceptions),
            approvals_requested=approvals_requested,
            approvals_denied=denied,
            gross_revenue=money(revenue),
            total_cost=money(cost),
            net_profit=money(revenue - cost),
            average_roi=money(average_roi),
        )

    def _write_artifacts(self, target: Path, report: RunReport) -> None:
        # Runtime handoffs carry the shipping address so the buyer can fulfill;
        # persisted audit artifacts deliberately redact customer PII.
        redacted_orders = [redact(order) for order in to_jsonable(report.orders)]
        run_payload = to_jsonable(report)
        run_payload["orders"] = redacted_orders
        write_json(target / "discovery.json", report.discovery)
        write_json(target / "dossier.json", report.dossier)
        write_json(target / "listings.json", report.listings)
        write_json(target / "orders.json", redacted_orders)
        write_json(target / "receipts.json", report.receipts)
        write_json(target / "sync_events.json", report.sync_events)
        write_json(target / "approvals.json", report.approvals)
        write_json(target / "events.json", self.events.records)
        write_json(target / "run.json", run_payload)
        (target / "summary.md").write_text(self._summary(report), encoding="utf-8")

    def _summary(self, report: RunReport) -> str:
        metrics = report.metrics
        lines = [
            f"# Simulation run {report.run_id}",
            "",
            f"- Mode: `{report.mode}`",
            f"- Scenario: `{report.scenario}`",
            f"- Seed: `{report.seed}`",
            f"- Duration: {report.started_at:%Y-%m-%d %H:%M:%S} -> "
            f"{report.finished_at:%H:%M:%S} UTC",
            "",
            "## Pipeline",
            "",
            "| Stage | Result |",
            "| --- | --- |",
            f"| Markets evaluated | {metrics.markets_evaluated} |",
            f"| Cross-market pairs | {metrics.pairs_proposed} |",
            f"| Viable opportunities | {metrics.opportunities_found} |",
            f"| Rejected opportunities | {metrics.opportunities_rejected} |",
            f"| Listings published | {metrics.listings_published} |",
            f"| Listings blocked | {metrics.listings_blocked} |",
            f"| Orders received | {metrics.orders_received} |",
            f"| Orders fulfilled | {metrics.orders_fulfilled} |",
            f"| Exceptions | {metrics.exceptions} |",
            "",
            f"Selected pair: **{report.dossier.source_market} -> "
            f"{report.dossier.destination_market}**",
            "",
            "## Financials",
            "",
            "| Metric | Value |",
            "| --- | --- |",
            f"| Gross revenue (listed) | {format_money(metrics.gross_revenue, report.dossier.currency)} |",
            f"| Source cost paid | {format_money(metrics.total_cost, report.dossier.currency)} |",
            f"| Contribution (before destination fees) | {format_money(metrics.net_profit, report.dossier.currency)} |",
            f"| Average planned ROI | {metrics.average_roi:.2f}% |",
            "",
            "## Legal (UK baseline)",
            "",
            f"- Home jurisdiction: `{report.dossier.home_jurisdiction}`",
            f"- Opportunities requiring legal review: "
            f"{sum(1 for item in report.dossier.opportunities if item.legal.status == 'Requires Review')}"
            f" of {len(report.dossier.opportunities)}",
            "- Cross-border orders require customs, importer-of-record, tax, product-safety,",
            "  sanctions and data-protection checks before fulfilment.",
            "",
            "## Approvals",
            "",
            f"- Requested: {metrics.approvals_requested}",
            f"- Denied: {metrics.approvals_denied}",
            "",
            "## Exceptions",
            "",
        ]
        if report.exceptions:
            for item in report.exceptions:
                lines.append(f"- `{item.destination_order_id}`: {item.reason} - {item.detail}")
        else:
            lines.append("- None")
        lines.extend(
            [
                "",
                "## Artifacts",
                "",
                "- `run.json` - complete structured run report",
                "- `discovery.json`, `dossier.json`, `listings.json`",
                "- `orders.json`, `receipts.json`, `sync_events.json`, `approvals.json`",
                "- `events.json` - structured event log (PII redacted)",
                "",
                "> Simulation data is fictional. Marketplace URLs use the reserved "
                "`.invalid` TLD and fee schedules are illustrative.",
                "",
            ]
        )
        return "\n".join(lines)
