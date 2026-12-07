"""Marketplace adapter contract.

Agents only ever talk to marketplaces through this interface. Simulation and
live implementations can therefore be swapped without touching agent logic.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal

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


class MarketplaceAdapter(ABC):
    profile: MarketProfile

    @property
    def data_source(self) -> str:
        return self.profile.data_source

    @property
    def simulated(self) -> bool:
        return self.profile.data_source == "simulation"

    @property
    def supports_sourcing(self) -> bool:
        return self.profile.is_source

    @property
    def supports_selling(self) -> bool:
        return self.profile.is_destination

    @abstractmethod
    def offers(self, category: str | None = None) -> list[Product]:
        """Products this market can supply, optionally filtered by category."""

    @abstractmethod
    def benchmarks(self, category: str | None = None) -> list[Benchmark]:
        """Destination demand benchmarks for this market."""

    @abstractmethod
    def quote(self, sku: str, quantity: int = 1) -> SourceQuote:
        """Fetch a live price/stock quote immediately before purchasing."""

    @abstractmethod
    def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        """Place the source order after all guards have passed."""

    @abstractmethod
    def tracking(self, source_order_id: str) -> TrackingStatus:
        """Poll shipment status for a source order."""

    def publish_listing(self, request: PublishListingRequest) -> PublishedListing:
        """Publish a listing on the destination marketplace."""
        raise NotImplementedError

    def update_listing(
        self,
        destination_listing_id: str,
        *,
        price: Decimal,
        quantity: int,
        status: str,
    ) -> None:
        """Push a price/stock/status update to the destination marketplace."""
        raise NotImplementedError

    def upload_tracking(self, destination_order_id: str, tracking: TrackingInfo) -> None:
        """Upload carrier tracking to the destination marketplace."""
        raise NotImplementedError

    def poll_orders(self, since: datetime | None = None) -> list[OrderPayload]:
        """Return paid marketplace orders created/updated since the cursor."""
        raise NotImplementedError
