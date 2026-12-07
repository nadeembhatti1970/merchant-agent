"""Merchandiser: match products across markets and validate unit economics."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from ..adapters.base import MarketplaceAdapter
from ..adapters.registry import AdapterRegistry
from ..compliance import ComplianceChecker
from ..config import Settings
from ..economics import (
    build_economics_inputs,
    compute_unit_economics,
    estimate_economics,
    required_sell_price,
)
from ..events import EventLog
from ..legal import LegalChecker
from ..marketdata import Benchmark, MarketProfile, SourceOffer
from ..schemas import (
    ArbitrageDossier,
    DestinationBenchmark,
    Identifiers,
    MarketPair,
    Opportunity,
    Rejection,
    SourceListing,
    SupplierMetrics,
)
from .base import BaseAgent


class MerchandiserAgent(BaseAgent):
    name = "merchandiser"

    def __init__(
        self,
        settings: Settings,
        registry: AdapterRegistry,
        events: EventLog,
        compliance: ComplianceChecker | None = None,
    ) -> None:
        super().__init__(settings, registry, events)
        self.compliance = compliance or ComplianceChecker()
        self.legal = LegalChecker(settings)

    def build_dossier(
        self,
        pair: MarketPair,
        categories: list[str] | None = None,
    ) -> ArbitrageDossier:
        source = self.registry.get(pair.source_slug)
        destination = self.registry.get(pair.destination_slug)
        wanted = [category.strip().lower() for category in (categories or []) if category.strip()]

        benchmarks = destination.benchmarks()
        if wanted:
            benchmarks = [item for item in benchmarks if item.category.lower() in wanted]

        opportunities: list[Opportunity] = []
        rejections: list[Rejection] = []
        for benchmark in benchmarks:
            result = self._evaluate(benchmark, source, destination.profile)
            if isinstance(result, Rejection):
                rejections.append(result)
            else:
                opportunities.append(result)

        opportunities.sort(key=lambda item: item.unit_economics.net_profit, reverse=True)
        opportunities = opportunities[: self.settings.max_opportunities]

        dossier = ArbitrageDossier(
            generated_at=datetime.now(UTC),
            mode=self.settings.mode,
            source_market=source.profile.platform_name,
            destination_market=destination.profile.platform_name,
            source_slug=source.profile.slug,
            destination_slug=destination.profile.slug,
            home_jurisdiction=self.settings.home_jurisdiction,
            currency=self.settings.currency,
            thresholds=self.settings.thresholds(),
            opportunities=opportunities,
            rejections=rejections,
        )
        self.emit(
            "MERCHANDISING_COMPLETED",
            source_market=pair.source_slug,
            destination_market=pair.destination_slug,
            opportunities=len(opportunities),
            rejected=len(rejections),
            top_opportunity=opportunities[0].opportunity_id if opportunities else None,
        )
        return dossier

    # -- evaluation ---------------------------------------------------------
    def _evaluate(
        self,
        benchmark: Benchmark,
        source: MarketplaceAdapter,
        destination: MarketProfile,
    ) -> Opportunity | Rejection:
        product = next(
            (item for item in source.offers() if item.upc == benchmark.upc and item.sku == benchmark.sku),
            None,
        )
        if product is None:
            return self._reject(
                benchmark.title,
                benchmark.sku,
                "NO_DESTINATION_MATCH",
                "No source listing matched the destination UPC exactly.",
            )
        source_offer = product.offer_for(source.profile.slug)
        if source_offer is None:
            return self._reject(
                product.title,
                product.sku,
                "NO_DESTINATION_MATCH",
                "Product has no source offers.",
            )

        if product.condition.lower() != benchmark.condition.lower():
            return self._reject(
                product.title,
                product.sku,
                "CONDITION_MISMATCH",
                f"Source condition '{product.condition}' does not match destination "
                f"benchmark condition '{benchmark.condition}'.",
            )

        compliance = self.compliance.evaluate(product, destination)
        if compliance.blocked:
            return self._reject(
                product.title,
                product.sku,
                compliance.reason_code or "PROHIBITED_ITEM",
                "; ".join(compliance.notes) or "Blocked by compliance policy.",
            )

        destination_country = (
            destination.supported_regions[0]
            if destination.supported_regions
            else self.settings.home_jurisdiction
        )
        legal = self.legal.assess(
            product.category,
            destination_country,
            origin_country=source_offer.ships_from,
            brand_gated=product.ip_gated,
        )
        if legal.status == "Blocked":
            return self._reject(
                product.title,
                product.sku,
                "LEGAL_BLOCKED",
                "; ".join(legal.notes + legal.requirements),
            )

        if product.flash_sale:
            return self._reject(
                product.title,
                product.sku,
                "PRICE_VOLATILITY",
                "Source price is a temporary flash sale and is not a stable cost basis.",
            )

        if source_offer.seller_rating < self.settings.min_seller_rating:
            return self._reject(
                product.title,
                product.sku,
                "SUPPLIER_RATING_LOW",
                f"Seller rating {source_offer.seller_rating:.1f}% is below the "
                f"{self.settings.min_seller_rating:.1f}% minimum.",
            )

        if source_offer.estimated_delivery_days > self.settings.max_source_delivery_days:
            return self._reject(
                product.title,
                product.sku,
                "DELIVERY_TOO_SLOW",
                f"Estimated delivery {source_offer.estimated_delivery_days} days exceeds "
                f"{self.settings.max_source_delivery_days} days.",
            )

        if source_offer.stock < self.settings.min_stock_depth:
            return self._reject(
                product.title,
                product.sku,
                "STOCK_TOO_LOW",
                f"Only {source_offer.stock} units available; minimum depth is "
                f"{self.settings.min_stock_depth}.",
            )

        source_total = source_offer.price + source_offer.shipping_cost
        if source_total > self.settings.budget_per_order:
            return self._reject(
                product.title,
                product.sku,
                "BUDGET_EXCEEDED",
                f"Source total {source_total:.2f} exceeds the per-order budget "
                f"{self.settings.budget_per_order:.2f}.",
            )

        economics = estimate_economics(product, source_offer, benchmark, destination, self.settings)
        if economics.net_profit < self.settings.min_net_profit:
            return self._reject(
                product.title,
                product.sku,
                "PROFIT_TOO_LOW",
                f"Net profit {economics.net_profit:.2f} is below the "
                f"{self.settings.min_net_profit:.2f} minimum.",
            )
        if economics.roi_percentage < self.settings.min_roi_percentage:
            return self._reject(
                product.title,
                product.sku,
                "ROI_TOO_LOW",
                f"ROI {economics.roi_percentage:.2f}% is below the "
                f"{self.settings.min_roi_percentage:.2f}% minimum.",
            )

        required = required_sell_price(
            economics.total_landed_cost,
            destination.fees,
            self.settings.return_buffer_rate,
            self.settings.min_net_profit,
        )
        if required is None:
            return self._reject(
                product.title,
                product.sku,
                "CANNOT_HIT_MARGIN_AT_COMPETITIVE_PRICE",
                "Proportional fees consume the entire sale price.",
            )

        premium_cap = benchmark.price * (Decimal(1) + self.settings.max_price_premium)
        recommended = max(benchmark.price, required)
        if recommended > premium_cap:
            return self._reject(
                product.title,
                product.sku,
                "CANNOT_HIT_MARGIN_AT_COMPETITIVE_PRICE",
                f"Required price {recommended:.2f} exceeds the competitive cap "
                f"{premium_cap:.2f}.",
            )

        compliance_notes = list(compliance.notes)
        if not source.profile.fees.dropshipping_allowed:
            compliance_notes.append(
                f"{source.profile.platform_name} policy requires seller-of-record review "
                "for retail drop-shipping; confirm fulfillment method before scaling."
            )
        compliance_notes.append(
            f"Legal: {legal.origin_jurisdiction}->{legal.destination_jurisdiction} "
            f"({legal.destination_name}) status {legal.status}; see the legal "
            "requirements attached to this opportunity."
        )
        compliance_notes.extend(legal.notes)

        final_economics = economics
        if recommended != benchmark.price:
            final_economics = compute_unit_economics(
                build_economics_inputs(
                    product,
                    source_offer,
                    benchmark,
                    destination,
                    self.settings,
                    sell_price=recommended,
                )
            )

        return Opportunity(
            opportunity_id=f"OPP-{product.sku}-{destination.slug.upper()}",
            product_title=product.title,
            brand=product.brand,
            category=product.category,
            condition=product.condition,
            identifiers=Identifiers(upc=product.upc, mpn=product.mpn, sku=product.sku),
            source_listing=self._source_listing(source_offer, product.sku),
            supplier_metrics=SupplierMetrics(
                seller_name=source_offer.seller_name,
                rating_percentage=source_offer.seller_rating,
                completed_orders=source_offer.completed_orders,
                stock_depth=source_offer.stock,
                estimated_delivery_days=source_offer.estimated_delivery_days,
                ships_from=source_offer.ships_from,
            ),
            destination_benchmark=DestinationBenchmark(
                reference_url=benchmark.url,
                target_sell_price=benchmark.price,
                currency=benchmark.currency,
                estimated_monthly_sales=benchmark.monthly_sales,
                competition_seller_count=benchmark.competition_seller_count,
                condition=benchmark.condition,
            ),
            unit_economics=final_economics,
            recommended_sell_price=recommended,
            quantity_available=source_offer.stock,
            compliance_status=(
                "Requires Review"
                if compliance.status == "Requires Review"
                or legal.status == "Requires Review"
                else "Approved"
            ),
            compliance_notes=compliance_notes,
            legal=legal,
        )

    @staticmethod
    def _source_listing(offer: SourceOffer, sku: str) -> SourceListing:
        return SourceListing(
            url=offer.url(sku),
            price=offer.price,
            shipping_cost=offer.shipping_cost,
            currency=offer.currency,
            seller_rating=f"{offer.seller_rating:.1f}%",
            estimated_delivery_days=offer.estimated_delivery_days,
            seller_name=offer.seller_name,
            ships_from=offer.ships_from,
        )

    @staticmethod
    def _reject(title: str, sku: str, code: str, details: str) -> Rejection:
        return Rejection(product_title=title, sku=sku, reason_code=code, details=details)
