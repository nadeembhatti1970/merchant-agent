"""Live marketplace integration scaffolding.

No production marketplace adapter ships in this repository: marketplace APIs,
approval requirements, and tax/product rules differ and must be verified
against current documentation. The registry instead loads operator-supplied
adapter classes when live mode is explicitly enabled:

    MERCHANT_AGENT_MODE=live
    MERCHANT_AGENT_LIVE_ADAPTERS=["ebay"]
    MERCHANT_AGENT_MARKET_PROFILES_FILE=/etc/merchant-agent/market_profiles.json

This keeps simulation the default while allowing a live adapter to be rolled
out without changing the agent contracts. Built-in adapter classes live in
``live_adapters.py``; the enabled slugs select them directly. Adapters receive
a verified ``MarketProfile`` and the credentials configured for their slug.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from ..config import Settings
from ..errors import LiveModeUnavailable
from ..jsonio import read_json
from ..marketdata import (
    Benchmark,
    MarketProfile,
    Product,
    PublishedListing,
    PublishListingRequest,
    PurchaseRequest,
    PurchaseResult,
    SourceQuote,
    TrackingStatus,
)
from ..schemas import OrderPayload, TrackingInfo
from .base import MarketplaceAdapter


class LiveMarketplaceAdapter(MarketplaceAdapter):
    """Template for a real integration. Every method must fail loudly until implemented."""

    def __init__(
        self,
        profile: MarketProfile,
        *,
        credentials: dict[str, str],
        settings: Settings | None = None,
    ) -> None:
        if profile.data_source != "live":
            raise LiveModeUnavailable(
                f"live adapter for {profile.platform_name} received a non-live profile"
            )
        if not credentials:
            raise LiveModeUnavailable(
                f"live adapter for {profile.platform_name} requires credentials"
            )
        self.profile = profile
        self.credentials = credentials
        self.settings = settings

    def offers(self, category: str | None = None) -> list[Product]:
        raise NotImplementedError("implement the platform's catalog/search API")

    def benchmarks(self, category: str | None = None) -> list[Benchmark]:
        raise NotImplementedError("implement the platform's demand/pricing API")

    def quote(self, sku: str, quantity: int = 1) -> SourceQuote:
        raise NotImplementedError("implement the platform's live price/stock lookup")

    def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        raise NotImplementedError("implement the platform's checkout API")

    def tracking(self, source_order_id: str) -> TrackingStatus:
        raise NotImplementedError("implement the platform's shipment API")

    def publish_listing(self, request: PublishListingRequest) -> PublishedListing:
        raise NotImplementedError("implement the platform's listing-publish API")

    def update_listing(
        self,
        destination_listing_id: str,
        *,
        price: Decimal,
        quantity: int,
        status: str,
    ) -> None:
        raise NotImplementedError("implement the platform's listing-update API")

    def upload_tracking(self, destination_order_id: str, tracking: TrackingInfo) -> None:
        raise NotImplementedError("implement the platform's tracking-upload API")

    def poll_orders(self, since: datetime | None = None) -> list[OrderPayload]:
        raise NotImplementedError("implement the platform's order-polling API")

    def credential(self, name: str, *, required: bool = True) -> str | None:
        """Read a credential supplied by Settings without logging its value."""
        value = self.credentials.get(name)
        if required and not value:
            raise LiveModeUnavailable(
                f"{self.profile.platform_name} live adapter is missing credential '{name}'"
            )
        return value


def load_live_profiles(settings: Settings) -> dict[str, MarketProfile]:
    if settings.market_profiles_file is None:
        raise LiveModeUnavailable(
            "Live mode requires MERCHANT_AGENT_MARKET_PROFILES_FILE pointing at "
            "verified, dated market profiles"
        )
    path = Path(settings.market_profiles_file)
    if not path.exists():
        raise LiveModeUnavailable(f"market profiles file not found: {path}")
    payload = read_json(path)
    if isinstance(payload, dict):
        items = payload.get("markets") or payload.get("market_profiles") or []
    elif isinstance(payload, list):
        items = payload
    else:
        raise LiveModeUnavailable("market profiles file must be a list or {'markets': [...]}")
    profiles: dict[str, MarketProfile] = {}
    for item in items:
        profile = MarketProfile.model_validate(item)
        if profile.data_source != "live":
            raise LiveModeUnavailable(
                f"profile {profile.slug} must set data_source='live'"
            )
        profiles[profile.slug] = profile
    if not profiles:
        raise LiveModeUnavailable("market profiles file contains no markets")
    return profiles


def build_live_adapters(settings: Settings) -> dict[str, MarketplaceAdapter]:
    """Instantiate configured live adapters. Simulation never calls this."""
    if not settings.live_adapters:
        raise LiveModeUnavailable(
            "Live mode requires MERCHANT_AGENT_LIVE_ADAPTERS, for example "
            '["ebay"]'
        )
    from .live_adapters import LIVE_ADAPTER_REGISTRY

    profiles = load_live_profiles(settings)
    adapters: dict[str, MarketplaceAdapter] = {}
    for slug in settings.live_adapters:
        profile = profiles.get(slug)
        if profile is None:
            raise LiveModeUnavailable(
                f"enabled live adapter {slug!r} has no profile in "
                f"{settings.market_profiles_file}"
            )
        adapter_class = LIVE_ADAPTER_REGISTRY.get(slug)
        if adapter_class is None:
            raise LiveModeUnavailable(
                f"no built-in live adapter for {slug!r}; supported slugs: "
                + ", ".join(sorted(LIVE_ADAPTER_REGISTRY))
            )
        credentials = settings.live_credentials_for(slug)
        if not credentials:
            raise LiveModeUnavailable(
                f"enabled live adapter {slug!r} has no credentials configured"
            )
        adapter = adapter_class(profile, credentials=credentials, settings=settings)
        adapters[slug] = adapter
    return adapters

