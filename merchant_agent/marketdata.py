"""Internal marketplace data models shared by adapters and agents.

These are *not* handoff contracts (see ``schemas.py``). They describe the
marketplace side of the world: fee schedules, offers, destination benchmarks,
live quotes, and purchase results.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from .schemas import DataSource, Role, ShippingAddress


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeeSchedule(_Model):
    subscription: str = "$0.00/month"
    listing_fee: Decimal = Field(default=Decimal("0"), ge=0)
    commission_rate: Decimal = Field(ge=0, le=1)
    payment_processing_rate: Decimal = Field(ge=0, le=1)
    payment_processing_fixed: Decimal = Field(default=Decimal("0"), ge=0)
    fx_spread_rate: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    supports_gift_option: bool = True
    seller_of_record_required: bool = True
    dropshipping_allowed: bool = False

    def summary(self) -> dict[str, str]:
        return {
            "subscription": self.subscription,
            "commission_rate": f"{self.commission_rate * 100:.2f}%",
            "payment_processing": (
                f"{self.payment_processing_rate * 100:.2f}%"
                f" + {self.payment_processing_fixed:.2f} fixed"
            ),
        }

    @property
    def proportional_rate(self) -> Decimal:
        """Commission + payment rate, excluding the fixed component."""
        return self.commission_rate + self.payment_processing_rate


class MarketProfile(_Model):
    slug: str
    platform_name: str
    role: Role
    url: str
    fees: FeeSchedule
    supported_regions: list[str]
    currencies: list[str]
    vat_rate: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    category_focus: list[str] = Field(default_factory=list)
    dropshipping_policy_notes: str
    restricted_categories: list[str] = Field(default_factory=list)
    data_source: DataSource = "simulation"

    @property
    def is_source(self) -> bool:
        return self.role in ("Source", "Both")

    @property
    def is_destination(self) -> bool:
        return self.role in ("Destination", "Both")


class SourceOffer(_Model):
    market: str
    price: Decimal = Field(gt=0)
    shipping_cost: Decimal = Field(ge=0)
    seller_name: str
    seller_rating: float = Field(ge=0, le=100)
    completed_orders: int = Field(ge=0)
    stock: int = Field(ge=0)
    estimated_delivery_days: int = Field(ge=0)
    ships_from: str
    currency: str = "USD"

    def url(self, sku: str) -> str:
        """Reserved ``.invalid`` domain: these are never live URLs."""
        return f"https://{self.market}.simulation.invalid/item/{sku}"


class DestinationBenchmarkInput(_Model):
    market: str
    price: Decimal = Field(gt=0)
    monthly_sales: int = Field(ge=0)
    competition_seller_count: int = Field(ge=0)
    condition: str = "new"
    currency: str = "USD"

    def url(self, sku: str) -> str:
        return f"https://{self.market}.simulation.invalid/ip/{sku}"


class Product(_Model):
    sku: str
    upc: str
    mpn: str
    title: str
    brand: str
    category: str
    condition: str = "new"
    duty_rate: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    ip_gated: bool = False
    prohibited: bool = False
    prohibited_reason: str = ""
    flash_sale: bool = False
    offers: list[SourceOffer]
    benchmarks: list[DestinationBenchmarkInput] = Field(default_factory=list)

    def offer_for(self, market_slug: str) -> SourceOffer | None:
        for offer in self.offers:
            if offer.market == market_slug:
                return offer
        return None

    def benchmark_for(self, market_slug: str) -> DestinationBenchmarkInput | None:
        for benchmark in self.benchmarks:
            if benchmark.market == market_slug:
                return benchmark
        return None


class SourceQuote(_Model):
    """A live price/stock check performed immediately before purchasing."""

    market: str
    sku: str
    price: Decimal = Field(ge=0)
    shipping_cost: Decimal = Field(ge=0)
    currency: str
    stock: int = Field(ge=0)
    estimated_delivery_days: int = Field(ge=0)
    url: str
    fetched_at: datetime
    simulated: bool = True

    @property
    def total(self) -> Decimal:
        return self.price + self.shipping_cost


class PublishListingRequest(_Model):
    client_reference: str
    internal_sku: str
    title: str
    description: str
    price: Decimal = Field(gt=0)
    currency: str
    quantity: int = Field(ge=0)
    handling_time_days: int = Field(ge=0)
    category: str
    images: list[str] = Field(default_factory=list)


class PublishedListing(_Model):
    destination_listing_id: str
    destination_url: str
    status: str = "Active"
    quantity: int = Field(ge=0)


class PurchaseRequest(_Model):
    sku: str
    quantity: int = Field(ge=1)
    max_total: Decimal = Field(gt=0)
    shipping_address: ShippingAddress
    suppress_invoice: bool = True
    idempotency_key: str


class PurchaseResult(_Model):
    source_order_id: str
    market: str
    sku: str
    quantity: int
    item_price: Decimal = Field(ge=0)
    shipping_cost: Decimal = Field(ge=0)
    total_paid: Decimal = Field(ge=0)
    currency: str
    placed_at: datetime
    estimated_delivery_date: date
    carrier: str
    tracking_number: str
    tracking_url: str
    status: str


class TrackingStatus(_Model):
    source_order_id: str
    carrier: str
    tracking_number: str
    tracking_url: str
    status: str
    last_update: datetime
    estimated_delivery_date: date | None = None


class Benchmark(_Model):
    market: str
    sku: str
    upc: str
    title: str
    category: str
    condition: str
    price: Decimal = Field(gt=0)
    currency: str
    monthly_sales: int = Field(ge=0)
    competition_seller_count: int = Field(ge=0)
    url: str


class SimulationData(_Model):
    notice: str
    markets: list[MarketProfile]
    products: list[Product]
    customers: list[ShippingAddress]
