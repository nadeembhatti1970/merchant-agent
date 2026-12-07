from __future__ import annotations

from decimal import Decimal

from merchant_agent.adapters.simulation import SimulationWorld
from merchant_agent.compliance import ComplianceChecker
from merchant_agent.marketdata import Product


def _world() -> SimulationWorld:
    return SimulationWorld.load()


def _product(world: SimulationWorld, sku: str) -> Product:
    return world.product(sku)


def test_prohibited_lithium_battery_is_blocked() -> None:
    world = _world()
    result = ComplianceChecker().evaluate(
        _product(world, "SRC-1010"), world.market("onbuy")
    )
    assert result.blocked
    assert result.reason_code == "PROHIBITED_ITEM"
    assert "Lithium" in result.notes[0]


def test_restricted_category_is_blocked() -> None:
    world = _world()
    product = _product(world, "SRC-1011")  # fragrance
    result = ComplianceChecker().evaluate(product, world.market("amazon"))
    assert result.blocked
    assert result.reason_code in ("PROHIBITED_ITEM", "RESTRICTED_CATEGORY")


def test_brand_gating_requires_review_but_is_not_blocked() -> None:
    world = _world()
    result = ComplianceChecker().evaluate(
        _product(world, "SRC-1002"), world.market("onbuy")
    )
    assert not result.blocked
    assert result.status == "Requires Review"
    assert any("gated" in note for note in result.notes)


def test_destination_policy_requires_review() -> None:
    world = _world()
    etsy = world.market("etsy")
    result = ComplianceChecker().evaluate(_product(world, "SRC-1001"), etsy)
    assert not result.blocked
    assert result.status == "Requires Review"
    assert any("drop-shipping" in note for note in result.notes)


def test_clean_product_is_approved() -> None:
    world = _world()
    result = ComplianceChecker().evaluate(
        _product(world, "SRC-1001"), world.market("onbuy")
    )
    assert result.status == "Approved"
    assert not result.blocked


def test_keyword_scan_catches_hazmat_language() -> None:
    world = _world()
    product = Product(
        sku="TEST-1",
        upc="1",
        mpn="1",
        title="Flammable aerosol cleaner",
        brand="Test",
        category="electronics",
        duty_rate=Decimal("0"),
        offers=[],
    )
    result = ComplianceChecker().evaluate(product, world.market("amazon"))
    assert result.blocked
    assert result.reason_code == "PROHIBITED_ITEM"
