from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from merchant_agent.adapters.registry import AdapterRegistry
from merchant_agent.adapters.simulation import SimulationWorld
from merchant_agent.config import Settings
from merchant_agent.errors import OutOfStock, PriceLimitExceeded, ProductNotFound
from merchant_agent.marketdata import PurchaseRequest
from merchant_agent.schemas import ShippingAddress


def _address() -> ShippingAddress:
    return ShippingAddress(
        full_name="Alex Morgan",
        address_line_1="100 Simulation Way",
        city="Springfield",
        state_province="IL",
        postal_code="62704",
        country_code="GB",
        phone="+1-555-0101",
    )


def test_world_loads_all_markets_and_products() -> None:
    world = SimulationWorld.load()
    assert len(world.markets) == 11
    assert len(world.products) == 12
    assert world.market("ebay").is_source
    assert world.market("onbuy").is_destination
    assert all(market.data_source == "simulation" for market in world.markets.values())


def test_registry_lists_source_and_destination_markets(settings: Settings) -> None:
    registry = AdapterRegistry(settings)
    source_slugs = {adapter.profile.slug for adapter in registry.source_markets()}
    destination_slugs = {adapter.profile.slug for adapter in registry.destination_markets()}
    assert source_slugs == {"ebay", "aliexpress", "temu"}
    assert destination_slugs == {"amazon", "onbuy"}


def test_quote_reflects_overlays() -> None:
    world = SimulationWorld.load()
    adapter = world.adapter("ebay")
    assert adapter.quote("SRC-1001").price == Decimal("89.99")
    world.set_price("SRC-1001", "ebay", Decimal("99.99"))
    world.set_stock("SRC-1001", "ebay", 4)
    quote = adapter.quote("SRC-1001")
    assert quote.price == Decimal("99.99")
    assert quote.stock == 4
    world.reset_overlays()
    assert adapter.quote("SRC-1001").price == Decimal("89.99")


def test_purchase_decrements_stock_and_returns_tracking() -> None:
    world = SimulationWorld.load()
    adapter = world.adapter("ebay")
    request = PurchaseRequest(
        sku="SRC-1001",
        quantity=2,
        max_total=Decimal("200"),
        shipping_address=_address(),
        idempotency_key="key-1",
    )
    result = adapter.purchase(request)
    assert result.total_paid == Decimal("179.98")
    assert result.quantity == 2
    assert result.carrier == "SimuExpress"
    assert result.tracking_number.startswith("SIMEBA")
    assert result.tracking_url.startswith("https://track.simulation.invalid/")
    assert isinstance(result.estimated_delivery_date, date)
    assert adapter.quote("SRC-1001").stock == 40
    tracking = adapter.tracking(result.source_order_id)
    assert tracking.tracking_number == result.tracking_number


def test_purchase_enforces_max_total() -> None:
    world = SimulationWorld.load()
    adapter = world.adapter("ebay")
    with pytest.raises(PriceLimitExceeded):
        adapter.purchase(
            PurchaseRequest(
                sku="SRC-1001",
                quantity=1,
                max_total=Decimal("10"),
                shipping_address=_address(),
                idempotency_key="key-2",
            )
        )


def test_purchase_enforces_stock() -> None:
    world = SimulationWorld.load()
    world.set_stock("SRC-1001", "ebay", 1)
    adapter = world.adapter("ebay")
    with pytest.raises(OutOfStock):
        adapter.purchase(
            PurchaseRequest(
                sku="SRC-1001",
                quantity=2,
                max_total=Decimal("500"),
                shipping_address=_address(),
                idempotency_key="key-3",
            )
        )


def test_unknown_sku_raises() -> None:
    world = SimulationWorld.load()
    with pytest.raises(ProductNotFound):
        world.adapter("ebay").quote("DOES-NOT-EXIST")
    with pytest.raises(KeyError):
        world.adapter("unknown-market")


def test_price_shock_is_multiplicative() -> None:
    world = SimulationWorld.load()
    price = world.apply_price_shock("SRC-1001", "ebay", Decimal("2.5"))
    assert price == Decimal("224.975")
    assert world.current_price("SRC-1001", "ebay") == Decimal("224.975")
