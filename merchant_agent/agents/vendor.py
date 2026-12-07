"""Vendor: publish listings, capture orders, sync price/stock, upload tracking.

Pricing protection is enforced in three places: margins are re-checked at the
final listed price, ``max_buy_price`` is derived from the source cost basis
with a small tolerance, and the buyer hard-stops above that ceiling.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from ..adapters.base import MarketplaceAdapter
from ..adapters.registry import AdapterRegistry
from ..config import Settings
from ..copywriting import Copywriter, TemplateCopywriter
from ..economics import required_sell_price
from ..errors import InvalidOrder
from ..events import EventLog
from ..hitl import ApprovalGate
from ..marketdata import PublishListingRequest
from ..money import ceil_money, money
from ..schemas import (
    ArbitrageDossier,
    FulfillmentReceipt,
    Listing,
    Opportunity,
    OrderPayload,
    ShippingAddress,
    SyncEvent,
    VendorEvent,
)
from ..state import StateStore
from .base import BaseAgent


@dataclass
class PublishResult:
    listings: list[Listing] = field(default_factory=list)
    blocked: list[dict[str, str]] = field(default_factory=list)


class VendorAgent(BaseAgent):
    name = "vendor"

    def __init__(
        self,
        settings: Settings,
        registry: AdapterRegistry,
        events: EventLog,
        gate: ApprovalGate,
        state: StateStore,
        copywriter: Copywriter | None = None,
    ) -> None:
        super().__init__(settings, registry, events)
        self.gate = gate
        self.state = state
        self.copywriter = copywriter or TemplateCopywriter()
        self.fallback_copywriter = TemplateCopywriter()

    # -- publishing ---------------------------------------------------------
    def publish(self, dossier: ArbitrageDossier) -> PublishResult:
        destination = self.registry.get(dossier.destination_slug)
        result = PublishResult()
        for opportunity in dossier.opportunities:
            listing, rejection = self._publish_one(
                opportunity, destination, dossier.source_slug
            )
            if listing is not None:
                result.listings.append(listing)
            else:
                reason = rejection or "unknown"
                result.blocked.append(
                    {"opportunity_id": opportunity.opportunity_id, "reason": reason}
                )
                self.emit(
                    "LISTING_BLOCKED",
                    opportunity_id=opportunity.opportunity_id,
                    reason=reason,
                )
        return result

    def _publish_one(
        self,
        opportunity: Opportunity,
        destination: MarketplaceAdapter,
        source_slug: str,
    ) -> tuple[Listing | None, str | None]:
        profile = destination.profile
        listed_price = money(opportunity.recommended_sell_price)
        if opportunity.unit_economics.net_profit < self.settings.min_net_profit:
            return None, "margin_below_minimum"
        if opportunity.unit_economics.roi_percentage < self.settings.min_roi_percentage:
            return None, "roi_below_minimum"

        requires_review = (
            opportunity.compliance_status == "Requires Review"
            or opportunity.legal.status == "Requires Review"
        )
        decision = self.gate.authorize(
            "publish_listing",
            opportunity.opportunity_id,
            listed_price,
            profile.currencies[0] if profile.currencies else self.settings.currency,
            reason=(
                "compliance review required"
                if requires_review
                else "listing value above auto-publish limit"
            ),
            force=requires_review,
        )
        if not decision.approved:
            return None, "approval_denied"

        handling_days = opportunity.source_listing.estimated_delivery_days + 2
        try:
            copy = self.copywriter.listing_copy(
                opportunity, profile, handling_days, opportunity.quantity_available
            )
        except Exception as exc:  # never let copy generation stop fulfillment
            self.emit(
                "COPYWRITER_FALLBACK",
                opportunity_id=opportunity.opportunity_id,
                error_type=type(exc).__name__,
                error=str(exc)[:300],
            )
            copy = self.fallback_copywriter.listing_copy(
                opportunity, profile, handling_days, opportunity.quantity_available
            )
        published_listing = destination.publish_listing(
            PublishListingRequest(
                client_reference=opportunity.opportunity_id,
                internal_sku=opportunity.identifiers.sku,
                title=copy.title,
                description=copy.description,
                price=listed_price,
                currency=profile.currencies[0]
                if profile.currencies
                else self.settings.currency,
                quantity=opportunity.quantity_available,
                handling_time_days=handling_days,
                category=opportunity.category,
            )
        )
        listing_id = published_listing.destination_listing_id
        source_total = opportunity.source_listing.price + opportunity.source_listing.shipping_cost
        listing = Listing(
            internal_sku=opportunity.identifiers.sku,
            destination_market=profile.slug,
            destination_listing_id=listing_id,
            destination_url=published_listing.destination_url,
            listed_price=listed_price,
            currency=profile.currencies[0] if profile.currencies else self.settings.currency,
            status="Active",
            quantity=published_listing.quantity,
            handling_time_days=handling_days,
            product_category=opportunity.category,
            destination_jurisdiction=opportunity.legal.destination_jurisdiction,
            source_origin=opportunity.source_listing.ships_from,
            legal_status=opportunity.legal.status,
            legal_requirements=opportunity.legal.requirements,
            title=copy.title,
            description=copy.description,
            source_market=source_slug,
            source_sku=opportunity.identifiers.sku,
            source_url=opportunity.source_listing.url,
            max_buy_price=ceil_money(
                source_total * (Decimal(1) + self.settings.max_source_price_increase)
            ),
            benchmark_price=opportunity.destination_benchmark.target_sell_price,
            benchmark_monthly_sales=opportunity.destination_benchmark.estimated_monthly_sales,
            source_total_at_publish=money(source_total),
            landed_cost_at_publish=opportunity.unit_economics.total_landed_cost,
            compliance_status=opportunity.compliance_status,
            created_at=datetime.now(UTC),
        )
        self.state.save_listing(listing)
        self.emit(
            "LISTING_PUBLISHED",
            listing_id=listing.destination_listing_id,
            sku=listing.internal_sku,
            price=listing.listed_price,
            status=listing.status,
            compliance_status=listing.compliance_status,
        )
        return listing, None

    # -- order capture ------------------------------------------------------
    def capture_order(
        self,
        listing: Listing,
        destination_order_id: str,
        customer: ShippingAddress,
        *,
        quantity: int = 1,
        payment_status: Literal["PAID", "PENDING", "FAILED"] = "PAID",
    ) -> OrderPayload:
        if listing.status != "Active":
            raise InvalidOrder(f"listing {listing.destination_listing_id} is not active")
        if quantity < 1:
            raise InvalidOrder("quantity must be at least 1")
        source = self.registry.get(listing.source_market)
        order = OrderPayload(
            destination_order_id=destination_order_id,
            destination_listing_id=listing.destination_listing_id,
            destination_market=listing.destination_market,
            source_market=listing.source_market,
            source_sku=listing.source_sku,
            source_url=listing.source_url,
            quantity=quantity,
            max_buy_price=listing.max_buy_price,
            sale_price=listing.listed_price,
            currency=listing.currency,
            product_category=listing.product_category,
            destination_jurisdiction=listing.destination_jurisdiction,
            source_origin=listing.source_origin,
            legal_status=listing.legal_status,
            legal_requirements=listing.legal_requirements,
            shipping_address=customer,
            payment_status=payment_status,
            suppress_invoice=source.profile.fees.supports_gift_option,
        )
        self.emit(
            "ORDER_RECEIVED",
            destination_order_id=order.destination_order_id,
            listing_id=listing.destination_listing_id,
            quantity=quantity,
            payment_status=payment_status,
            order=order,
        )
        return order

    # -- post-fulfillment ---------------------------------------------------
    def upload_tracking(self, order: OrderPayload, receipt: FulfillmentReceipt) -> VendorEvent:
        tracking = receipt.tracking
        status = receipt.fulfillment_status
        if tracking is None or status not in ("PURCHASED", "SHIPPED"):
            raise InvalidOrder(
                f"cannot upload tracking for order {order.destination_order_id} "
                f"in status {status}"
            )
        event = VendorEvent(
            event_type="TRACKING_UPLOADED",
            order_payload=order,
            detail=(
                f"Uploaded {tracking.carrier} tracking {tracking.tracking_number} to "
                f"{order.destination_listing_id}"
            ),
            at=datetime.now(UTC),
        )
        destination = self.registry.get(order.destination_market)
        destination.upload_tracking(order.destination_order_id, tracking)
        self.emit(
            "TRACKING_UPLOADED",
            destination_order_id=order.destination_order_id,
            carrier=tracking.carrier,
            tracking_number=tracking.tracking_number,
            tracking_url=tracking.tracking_url,
        )
        return event

    # -- continuous sync ----------------------------------------------------
    def sync_listings(self, listings: list[Listing]) -> list[SyncEvent]:
        events: list[SyncEvent] = []
        for listing in listings:
            source = self.registry.get(listing.source_market)
            destination = self.registry.get(listing.destination_market)
            quote = source.quote(listing.source_sku)
            old_price = listing.listed_price
            old_quantity = listing.quantity
            update: dict[str, object] = {}
            action = "UNCHANGED"
            reason = "price and stock within tolerance"

            if quote.stock < self.settings.min_stock_depth:
                action = "PAUSED"
                reason = f"stock depth {quote.stock} below {self.settings.min_stock_depth}"
                update.update(status="Paused", quantity=0)
            elif quote.total > listing.max_buy_price:
                action = "PAUSED"
                reason = (
                    f"source total {quote.total:.2f} exceeded protected ceiling "
                    f"{listing.max_buy_price:.2f}"
                )
                update.update(status="Paused", quantity=0)
            else:
                ratio = (
                    listing.landed_cost_at_publish / listing.source_total_at_publish
                    if listing.source_total_at_publish > 0
                    else Decimal(1)
                )
                projected_landed = money(quote.total * ratio)
                required = required_sell_price(
                    projected_landed,
                    destination.profile.fees,
                    self.settings.return_buffer_rate,
                    self.settings.min_net_profit,
                )
                if required is None:
                    action = "PAUSED"
                    reason = "fees consume the entire sale price"
                    update.update(status="Paused", quantity=0)
                else:
                    new_price = max(listing.benchmark_price, required)
                    cap = listing.benchmark_price * (
                        Decimal(1) + self.settings.max_price_premium
                    )
                    if new_price > cap:
                        action = "PAUSED"
                        reason = (
                            f"required price {new_price:.2f} exceeds competitive cap {cap:.2f}"
                        )
                        update.update(status="Paused", quantity=0)
                    elif new_price != old_price or quote.stock != old_quantity:
                        action = "UPDATED"
                        reason = "source quote changed; repriced and resynced stock"
                        update.update(
                            listed_price=new_price,
                            quantity=quote.stock,
                            status="Active",
                        )

            new_listing = listing.model_copy(update=update) if update else listing
            if new_listing is not listing:
                self.state.save_listing(new_listing)
            if action != "UNCHANGED":
                destination.update_listing(
                    listing.destination_listing_id,
                    price=new_listing.listed_price,
                    quantity=new_listing.quantity,
                    status=new_listing.status,
                )
            event = SyncEvent(
                listing_sku=listing.internal_sku,
                action=action,
                reason=reason,
                old_price=old_price,
                new_price=new_listing.listed_price,
                old_quantity=old_quantity,
                new_quantity=new_listing.quantity,
                at=datetime.now(UTC),
            )
            events.append(event)
            self.emit(
                "LISTING_SYNCED",
                sku=listing.internal_sku,
                action=action,
                reason=reason,
                old_price=old_price,
                new_price=new_listing.listed_price,
                old_quantity=old_quantity,
                new_quantity=new_listing.quantity,
            )
        return events
