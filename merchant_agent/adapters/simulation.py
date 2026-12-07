"""Deterministic, offline marketplace simulation.

All records are fictional. URLs use the reserved ``.invalid`` TLD so nobody
mistakes simulated data for a live marketplace. The world holds mutable price
and stock overlays so tests (and the ``price_spike`` / ``stockout`` CLI
scenarios) can exercise guardrails without network access.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from ..errors import OutOfStock, PriceLimitExceeded, ProductNotFound
from ..jsonio import read_json
from ..marketdata import (
    Benchmark,
    MarketProfile,
    Product,
    PublishedListing,
    PublishListingRequest,
    PurchaseRequest,
    PurchaseResult,
    SimulationData,
    SourceQuote,
    TrackingStatus,
)
from ..schemas import OrderPayload, TrackingInfo
from .base import MarketplaceAdapter

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "simulation"
DEFAULT_DATA_FILE = DATA_DIR / "world.json"


class SimulationWorld:
    def __init__(self, data: SimulationData, seed: int = 0) -> None:
        self.notice = data.notice
        self.markets: dict[str, MarketProfile] = {m.slug: m for m in data.markets}
        self.products: list[Product] = data.products
        self.customers = data.customers
        self.seed = seed
        self._price: dict[tuple[str, str], Decimal] = {}
        self._stock: dict[tuple[str, str], int] = {}
        self._orders: dict[str, PurchaseResult] = {}
        self._order_counts: dict[str, int] = defaultdict(int)
        self._adapters: dict[str, SimulatedMarketplace] = {}
        self._validate()

    # -- loading ------------------------------------------------------------
    @classmethod
    def load(cls, path: Path | str | None = None, seed: int = 0) -> SimulationWorld:
        payload = read_json(path or DEFAULT_DATA_FILE)
        return cls(SimulationData.model_validate(payload), seed=seed)

    def _validate(self) -> None:
        for product in self.products:
            for offer in product.offers:
                if offer.market not in self.markets:
                    raise ValueError(f"offer references unknown market: {offer.market}")
                market = self.markets[offer.market]
                if not market.is_source:
                    raise ValueError(f"{offer.market} cannot be a source market")
            for benchmark in product.benchmarks:
                if benchmark.market not in self.markets:
                    raise ValueError(f"benchmark references unknown market: {benchmark.market}")
                if not self.markets[benchmark.market].is_destination:
                    raise ValueError(f"{benchmark.market} cannot be a destination market")

    # -- adapter access -----------------------------------------------------
    def adapter(self, slug: str) -> SimulatedMarketplace:
        if slug not in self.markets:
            raise KeyError(slug)
        if slug not in self._adapters:
            self._adapters[slug] = SimulatedMarketplace(self, self.markets[slug])
        return self._adapters[slug]

    def market(self, slug: str) -> MarketProfile:
        return self.markets[slug]

    # -- mutable overlays ---------------------------------------------------
    def current_price(self, sku: str, market: str) -> Decimal:
        product = self.product(sku)
        offer = product.offer_for(market)
        if offer is None:
            raise ProductNotFound(f"{sku} is not offered on {market}")
        return self._price.get((sku, market), offer.price)

    def current_stock(self, sku: str, market: str) -> int:
        product = self.product(sku)
        offer = product.offer_for(market)
        if offer is None:
            raise ProductNotFound(f"{sku} is not offered on {market}")
        return self._stock.get((sku, market), offer.stock)

    def set_price(self, sku: str, market: str, price: Decimal) -> None:
        self.product(sku)
        self._price[(sku, market)] = price

    def apply_price_shock(self, sku: str, market: str, multiplier: Decimal = Decimal("2.5")) -> Decimal:
        price = self.current_price(sku, market) * multiplier
        self.set_price(sku, market, price)
        return price

    def set_stock(self, sku: str, market: str, stock: int) -> None:
        self.product(sku)
        self._stock[(sku, market)] = max(0, stock)

    def reset_overlays(self) -> None:
        self._price.clear()
        self._stock.clear()

    # -- products and orders ------------------------------------------------
    def product(self, sku: str) -> Product:
        for product in self.products:
            if product.sku == sku:
                return product
        raise ProductNotFound(sku)

    def next_order_id(self, market: str) -> tuple[str, int]:
        self._order_counts[market] += 1
        sequence = self._order_counts[market]
        return f"SIM-{market[:3].upper()}-{sequence:06d}", sequence

    def record_order(self, result: PurchaseResult) -> None:
        self._orders[result.source_order_id] = result

    def order(self, source_order_id: str) -> PurchaseResult:
        try:
            return self._orders[source_order_id]
        except KeyError as exc:
            raise ProductNotFound(f"unknown source order {source_order_id}") from exc


class SimulatedMarketplace(MarketplaceAdapter):
    def __init__(self, world: SimulationWorld, profile: MarketProfile) -> None:
        self.world = world
        self.profile = profile

    # -- catalog ------------------------------------------------------------
    def offers(self, category: str | None = None) -> list[Product]:
        if not self.supports_sourcing:
            return []
        wanted = category.strip().lower() if category else None
        return [
            product
            for product in self.world.products
            if product.offer_for(self.profile.slug)
            and (wanted is None or product.category.lower() == wanted)
        ]

    def benchmarks(self, category: str | None = None) -> list[Benchmark]:
        if not self.supports_selling:
            return []
        wanted = category.strip().lower() if category else None
        results: list[Benchmark] = []
        for product in self.world.products:
            benchmark = product.benchmark_for(self.profile.slug)
            if benchmark is None:
                continue
            if wanted is not None and product.category.lower() != wanted:
                continue
            results.append(
                Benchmark(
                    market=self.profile.slug,
                    sku=product.sku,
                    upc=product.upc,
                    title=product.title,
                    category=product.category,
                    condition=benchmark.condition,
                    price=benchmark.price,
                    currency=benchmark.currency,
                    monthly_sales=benchmark.monthly_sales,
                    competition_seller_count=benchmark.competition_seller_count,
                    url=benchmark.url(product.sku),
                )
            )
        return sorted(results, key=lambda item: item.monthly_sales, reverse=True)

    # -- live-ish operations ------------------------------------------------
    def quote(self, sku: str, quantity: int = 1) -> SourceQuote:
        product = self.world.product(sku)
        offer = product.offer_for(self.profile.slug)
        if offer is None:
            raise ProductNotFound(f"{sku} is not offered on {self.profile.slug}")
        return SourceQuote(
            market=self.profile.slug,
            sku=sku,
            price=self.world.current_price(sku, self.profile.slug),
            shipping_cost=offer.shipping_cost,
            currency=offer.currency,
            stock=self.world.current_stock(sku, self.profile.slug),
            estimated_delivery_days=offer.estimated_delivery_days,
            url=offer.url(sku),
            fetched_at=datetime.now(UTC),
            simulated=True,
        )

    def purchase(self, request: PurchaseRequest) -> PurchaseResult:
        quote = self.quote(request.sku, request.quantity)
        if quote.stock < request.quantity:
            raise OutOfStock(
                f"{request.sku} has {quote.stock} units on {self.profile.slug} "
                f"(requested {request.quantity})"
            )
        total = (quote.price + quote.shipping_cost) * request.quantity
        if total > request.max_total:
            raise PriceLimitExceeded(
                f"{self.profile.slug} total {total:.2f} exceeds max {request.max_total:.2f}"
            )

        source_order_id, sequence = self.world.next_order_id(self.profile.slug)
        tracking_number = f"SIM{self.profile.slug[:3].upper()}{sequence:08d}"
        estimated = date.today() + timedelta(days=quote.estimated_delivery_days)
        result = PurchaseResult(
            source_order_id=source_order_id,
            market=self.profile.slug,
            sku=request.sku,
            quantity=request.quantity,
            item_price=quote.price,
            shipping_cost=quote.shipping_cost * request.quantity,
            total_paid=total,
            currency=quote.currency,
            placed_at=datetime.now(UTC),
            estimated_delivery_date=estimated,
            carrier="SimuExpress",
            tracking_number=tracking_number,
            tracking_url=f"https://track.simulation.invalid/{tracking_number}",
            status="in_transit",
        )
        current_stock = self.world.current_stock(request.sku, self.profile.slug)
        self.world.set_stock(request.sku, self.profile.slug, current_stock - request.quantity)
        self.world.record_order(result)
        return result

    def publish_listing(self, request: PublishListingRequest) -> PublishedListing:
        listing_id = f"{self.profile.slug[:2].upper()}-{request.client_reference}"
        return PublishedListing(
            destination_listing_id=listing_id,
            destination_url=f"https://{self.profile.slug}.simulation.invalid/ip/{listing_id}",
            status="Active",
            quantity=request.quantity,
        )

    def update_listing(
        self,
        destination_listing_id: str,
        *,
        price: Decimal,
        quantity: int,
        status: str,
    ) -> None:
        # Simulation keeps listing state in the StateStore; no external call.
        return None

    def upload_tracking(self, destination_order_id: str, tracking: TrackingInfo) -> None:
        # Simulation receipts already carry tracking; no marketplace call.
        return None

    def poll_orders(self, since: datetime | None = None) -> list[OrderPayload]:
        # Simulated orders are generated by the orchestrator, not polled.
        return []

    def tracking(self, source_order_id: str) -> TrackingStatus:
        result = self.world.order(source_order_id)
        return TrackingStatus(
            source_order_id=source_order_id,
            carrier=result.carrier,
            tracking_number=result.tracking_number,
            tracking_url=result.tracking_url,
            status=result.status,
            last_update=datetime.now(UTC),
            estimated_delivery_date=result.estimated_delivery_date,
        )
