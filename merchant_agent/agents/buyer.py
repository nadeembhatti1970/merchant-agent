"""Buyer: verify, purchase from the source market, and reconcile tracking.

Guards, in order: duplicate purchase (idempotency), payment clearance, address
compatibility, live stock, live price versus ``max_buy_price`` (margin
protection), and the HITL purchase gate. Any failure returns an
``EXCEPTION_HALTED`` receipt without placing an order.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..adapters.registry import AdapterRegistry
from ..config import Settings
from ..errors import MerchantAgentError, OutOfStock, PriceLimitExceeded
from ..events import EventLog
from ..hitl import ApprovalGate
from ..legal import LegalChecker
from ..marketdata import PurchaseRequest
from ..purchase_controls import PurchaseController
from ..schemas import (
    FulfillmentReceipt,
    OrderPayload,
    SourceOrderDetails,
    TrackingInfo,
)
from ..state import StateStore
from .base import BaseAgent

SHIPPED_STATES = {"in_transit", "shipped", "out_for_delivery", "delivered"}


class BuyerAgent(BaseAgent):
    name = "buyer"

    def __init__(
        self,
        settings: Settings,
        registry: AdapterRegistry,
        events: EventLog,
        gate: ApprovalGate,
        state: StateStore,
    ) -> None:
        super().__init__(settings, registry, events)
        self.gate = gate
        self.state = state
        self.legal = LegalChecker(settings)
        self.purchase_controls = PurchaseController(settings, state)

    def fulfill(self, order: OrderPayload) -> FulfillmentReceipt:
        now = datetime.now(UTC)

        existing = self.state.get_receipt(order.destination_order_id)
        if existing is not None:
            self.emit(
                "ORDER_IDEMPOTENT_REPLAY",
                destination_order_id=order.destination_order_id,
                source_order_id=existing.source_order_details.source_order_id
                if existing.source_order_details
                else None,
            )
            return existing.model_copy(
                update={"idempotent_replay": True, "fulfilled_at": now}
            )

        if order.payment_status != "PAID":
            return self._halt(
                order,
                "PAYMENT_NOT_CLEARED",
                f"payment status is {order.payment_status}",
            )

        legal = self.legal.assess(
            order.product_category,
            order.shipping_address.country_code,
            origin_country=order.source_origin,
        )
        if legal.status == "Blocked":
            return self._halt(
                order,
                "LEGAL_BLOCKED",
                "; ".join(legal.notes + legal.requirements),
            )

        source = self.registry.get(order.source_market)
        if order.shipping_address.country_code not in source.profile.supported_regions:
            return self._halt(
                order,
                "ADDRESS_NOT_SUPPORTED",
                f"{source.profile.platform_name} does not ship to "
                f"{order.shipping_address.country_code}",
            )

        try:
            quote = source.quote(order.source_sku, order.quantity)
        except MerchantAgentError as exc:
            return self._halt(order, "SOURCE_UNAVAILABLE", str(exc))

        if quote.stock < order.quantity:
            return self._halt(
                order,
                "OUT_OF_STOCK",
                f"only {quote.stock} units available at the source",
            )

        total = quote.total * order.quantity
        if total > order.max_buy_price:
            return self._halt(
                order,
                "PRICE_SPIKE",
                f"live source total {total:.2f} exceeds max buy price "
                f"{order.max_buy_price:.2f}",
            )

        purchase_decision = self.purchase_controls.evaluate(total, quote.currency)
        if not purchase_decision.allowed:
            return self._halt(
                order,
                purchase_decision.reason or "PURCHASE_CONTROL_BLOCKED",
                purchase_decision.detail,
            )

        legal_review = (
            legal.status == "Requires Review" and self.settings.legal_review_required
        )
        decision = self.gate.authorize(
            "purchase_order",
            order.destination_order_id,
            total,
            quote.currency,
            reason=(
                f"cross-border/legal review for {legal.destination_jurisdiction}"
                if legal_review
                else "purchase value above auto-purchase limit"
            ),
            force=legal_review,
        )
        if not decision.approved:
            return self._halt(
                order,
                "APPROVAL_DENIED",
                f"purchase approval denied by {decision.approver}: {decision.reason}",
            )

        try:
            result = source.purchase(
                PurchaseRequest(
                    sku=order.source_sku,
                    quantity=order.quantity,
                    max_total=order.max_buy_price,
                    shipping_address=order.shipping_address,
                    suppress_invoice=order.suppress_invoice,
                    idempotency_key=order.destination_order_id,
                )
            )
        except PriceLimitExceeded as exc:
            return self._halt(order, "PURCHASE_LIMIT_EXCEEDED", str(exc))
        except OutOfStock as exc:
            return self._halt(order, "OUT_OF_STOCK", str(exc))
        except MerchantAgentError as exc:
            return self._halt(order, "SOURCE_ERROR", str(exc))

        tracking_status = source.tracking(result.source_order_id)
        fulfillment_status = (
            "SHIPPED" if tracking_status.status in SHIPPED_STATES else "PURCHASED"
        )
        receipt = FulfillmentReceipt(
            destination_order_id=order.destination_order_id,
            fulfillment_status=fulfillment_status,
            source_order_details=SourceOrderDetails(
                source_market=source.profile.platform_name,
                source_order_id=result.source_order_id,
                actual_total_paid=result.total_paid,
                currency=result.currency,
                estimated_delivery_date=result.estimated_delivery_date,
                purchased_at=result.placed_at,
            ),
            tracking=TrackingInfo(
                carrier=tracking_status.carrier,
                tracking_number=tracking_status.tracking_number,
                tracking_url=tracking_status.tracking_url,
                status=tracking_status.status,
                estimated_delivery_date=tracking_status.estimated_delivery_date,
            ),
            idempotent_replay=False,
            fulfilled_at=now,
        )

        if not self.state.record_purchase(
            order.destination_order_id, result.source_order_id, receipt
        ):
            stored = self.state.get_receipt(order.destination_order_id)
            if stored is not None:
                return stored.model_copy(
                    update={"idempotent_replay": True, "fulfilled_at": now}
                )

        if order.sale_price > 0:
            self.state.record_revenue(
                order.destination_order_id,
                order.sale_price,
                order.currency,
                now,
            )

        self.emit(
            "ORDER_FULFILLED",
            destination_order_id=order.destination_order_id,
            source_order_id=result.source_order_id,
            total_paid=result.total_paid,
            currency=result.currency,
            tracking_number=result.tracking_number,
            carrier=result.carrier,
            margin_protected=total <= order.max_buy_price,
        )
        return receipt

    # -- helpers ------------------------------------------------------------
    def _halt(self, order: OrderPayload, reason: str, detail: str) -> FulfillmentReceipt:
        self.emit(
            "ORDER_EXCEPTION",
            destination_order_id=order.destination_order_id,
            reason=reason,
            detail=detail,
        )
        return FulfillmentReceipt(
            destination_order_id=order.destination_order_id,
            fulfillment_status="EXCEPTION_HALTED",
            exception_reason=reason,
            exception_detail=detail,
            fulfilled_at=datetime.now(UTC),
        )
