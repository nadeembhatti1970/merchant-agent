"""Market Scout: discover, score, and pair marketplaces.

Scoring is deterministic and configurable. Fee data in simulation mode is
fictional; in live mode the same models must be populated from verified
marketplace documentation.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from ..adapters.base import MarketplaceAdapter
from ..adapters.registry import AdapterRegistry
from ..config import Settings
from ..errors import MerchantAgentError
from ..events import EventLog
from ..marketdata import MarketProfile
from ..schemas import (
    DiscoveryReport,
    FeeSummary,
    MarketPair,
    RecommendedMarket,
)
from .base import BaseAgent


def _score(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


class MarketScoutAgent(BaseAgent):
    name = "market-scout"

    def __init__(
        self,
        settings: Settings,
        registry: AdapterRegistry,
        events: EventLog,
    ) -> None:
        super().__init__(settings, registry, events)

    # -- public API ---------------------------------------------------------
    def discover(
        self,
        regions: list[str] | None = None,
        categories: list[str] | None = None,
    ) -> DiscoveryReport:
        target_regions = [region.strip().upper() for region in (regions or []) if region.strip()]
        target_categories = [
            category.strip().lower() for category in (categories or []) if category.strip()
        ]

        markets = self._eligible_markets(target_regions)
        if not markets:
            raise MerchantAgentError(
                f"no simulated marketplaces support the requested regions: {target_regions}"
            )

        scored = sorted(
            ((self._market_score(adapter.profile, target_regions, target_categories), adapter)
             for adapter in markets),
            key=lambda item: (-item[0], item[1].profile.platform_name),
        )
        recommended = [
            self._recommended_market(rank, score, adapter)
            for rank, (score, adapter) in enumerate(scored, start=1)
        ]
        pairs = self._pairs(target_regions, target_categories)
        report = DiscoveryReport(
            generated_at=datetime.now(UTC),
            mode=self.settings.mode,
            target_regions=target_regions,
            target_categories=target_categories,
            recommended_markets=recommended,
            market_pairs=pairs,
        )
        self.emit(
            "MARKET_DISCOVERY_COMPLETED",
            markets_evaluated=len(markets),
            pairs_proposed=len(pairs),
            top_pair=f"{pairs[0].source_market} -> {pairs[0].destination_market}" if pairs else None,
        )
        return report

    # -- internals ----------------------------------------------------------
    @staticmethod
    def _overlap(left: list[str], right: list[str]) -> list[str]:
        return sorted(set(left) & set(right))

    def _eligible_markets(self, regions: list[str]) -> list[MarketplaceAdapter]:
        result = []
        for adapter in self.registry.all():
            if regions and not self._overlap(adapter.profile.supported_regions, regions):
                continue
            result.append(adapter)
        return result

    def _category_match(self, profile: MarketProfile, categories: list[str]) -> float:
        if not categories:
            return 1.0
        if not profile.category_focus:
            return 0.6
        focus = {item.lower() for item in profile.category_focus}
        return 1.0 if focus & set(categories) else 0.35

    def _market_score(
        self,
        profile: MarketProfile,
        regions: list[str],
        categories: list[str],
    ) -> Decimal:
        fee_drag = float(profile.fees.proportional_rate)
        fee_component = max(0.0, 1.0 - fee_drag / 0.35) * 30
        policy_component = (1.0 if profile.fees.dropshipping_allowed else 0.55) * 30
        region_component = (
            1.0
            if (not regions or self._overlap(profile.supported_regions, regions))
            else 0.0
        ) * 20
        category_component = self._category_match(profile, categories) * 20
        return _score(fee_component + policy_component + region_component + category_component)

    def _recommended_market(
        self,
        rank: int,
        score: Decimal,
        adapter: MarketplaceAdapter,
    ) -> RecommendedMarket:
        profile = adapter.profile
        flags: list[str] = []
        if not profile.fees.dropshipping_allowed:
            flags.append("retail drop-shipping restricted; seller-of-record required")
        if profile.fees.seller_of_record_required:
            flags.append("seller must be seller of record")
        return RecommendedMarket(
            rank=rank,
            platform_name=profile.platform_name,
            slug=profile.slug,
            role=profile.role,
            url=profile.url,
            fee_summary=FeeSummary(**profile.fees.summary()),
            dropshipping_policy_notes=profile.dropshipping_policy_notes,
            supported_regions=profile.supported_regions,
            currencies=profile.currencies,
            compliance_flags=flags,
            score=score,
            data_source=profile.data_source,
        )

    def _pairs(self, regions: list[str], categories: list[str]) -> list[MarketPair]:
        pairs: list[MarketPair] = []
        for source in self.registry.source_markets():
            for destination in self.registry.destination_markets():
                if source.profile.slug == destination.profile.slug:
                    continue
                pair = self._score_pair(source, destination, regions, categories)
                if pair is not None:
                    pairs.append(pair)
        pairs.sort(key=lambda item: (-item.score, item.source_slug, item.destination_slug))
        return pairs[: self.settings.max_market_pairs]

    def _score_pair(
        self,
        source: MarketplaceAdapter,
        destination: MarketplaceAdapter,
        regions: list[str],
        categories: list[str],
    ) -> MarketPair | None:
        src = source.profile
        dst = destination.profile

        common_regions = self._overlap(src.supported_regions, dst.supported_regions)
        if regions:
            common_regions = self._overlap(common_regions, regions)
        if not common_regions:
            return None
        if not self._overlap(src.currencies, dst.currencies):
            return None

        offers = source.offers()
        if categories:
            focused = [product for product in offers if product.category.lower() in categories]
            offers = focused or offers
        if not offers:
            return None

        fee_drag = float(dst.fees.proportional_rate)
        fee_component = max(0.0, 1.0 - fee_drag / 0.35) * 30
        source_policy = 1.0 if src.fees.dropshipping_allowed else 0.6
        destination_policy = 1.0 if dst.fees.dropshipping_allowed else 0.45
        policy_component = source_policy * destination_policy * 30

        delivery_values = [
            product.offer_for(src.slug).estimated_delivery_days
            for product in offers
            if product.offer_for(src.slug) is not None
        ]
        average_delivery = sum(delivery_values) / len(delivery_values)
        delivery_component = max(0.0, 1.0 - average_delivery / 30.0) * 20

        origin_hits = sum(
            1
            for product in offers
            if (offer := product.offer_for(src.slug)) and offer.ships_from in dst.supported_regions
        )
        origin_component = (origin_hits / len(offers)) * 20

        score = _score(fee_component + policy_component + delivery_component + origin_component)
        rationale = (
            f"{src.platform_name} can supply {len(offers)} catalog items into "
            f"{dst.platform_name} within {', '.join(common_regions)} using "
            f"{self._overlap(src.currencies, dst.currencies)[0]}; destination fee drag "
            f"{fee_drag * 100:.1f}%, average source transit {average_delivery:.0f} days, "
            f"origin overlap {origin_hits}/{len(offers)}."
        )
        if not dst.fees.dropshipping_allowed:
            rationale += " Destination policy requires seller-of-record review."
        if not src.fees.dropshipping_allowed:
            rationale += " Source policy restricts retail drop-shipping; seller-of-record review required."

        return MarketPair(
            source_market=src.platform_name,
            destination_market=dst.platform_name,
            source_slug=src.slug,
            destination_slug=dst.slug,
            pair_rationale=rationale,
            estimated_fee_drag_percentage=_score(fee_drag * 100),
            score=score,
        )
