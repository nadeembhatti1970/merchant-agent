from __future__ import annotations

from decimal import Decimal

from merchant_agent.config import Settings
from merchant_agent.economics import (
    EconomicsInputs,
    build_economics_inputs,
    compute_unit_economics,
    estimate_economics,
    required_sell_price,
)
from merchant_agent.marketdata import (
    Benchmark,
    DestinationBenchmarkInput,
    FeeSchedule,
    MarketProfile,
    Product,
    SourceOffer,
)


def _fees() -> FeeSchedule:
    return FeeSchedule(
        commission_rate=Decimal("0.10"),
        payment_processing_rate=Decimal("0.02"),
        payment_processing_fixed=Decimal("0"),
        listing_fee=Decimal("0"),
    )


def test_full_unit_economics_breakdown() -> None:
    economics = compute_unit_economics(
        EconomicsInputs(
            item_cost=Decimal("100"),
            shipping_cost=Decimal("10"),
            duty_rate=Decimal("0"),
            vat_rate=Decimal("0"),
            fx_rate=Decimal("0"),
            sell_price=Decimal("200"),
            commission_rate=Decimal("0.10"),
            payment_rate=Decimal("0.02"),
            payment_fixed=Decimal("0"),
            listing_fee=Decimal("0"),
            return_buffer_rate=Decimal("0.03"),
        )
    )
    assert economics.total_landed_cost == Decimal("110.00")
    assert economics.platform_fees == Decimal("20.00")
    assert economics.payment_fees == Decimal("4.00")
    assert economics.risk_buffer == Decimal("6.00")
    assert economics.total_cost_of_sale == Decimal("140.00")
    assert economics.net_profit == Decimal("60.00")
    assert economics.roi_percentage.quantize(Decimal("0.01")) == Decimal("42.86")
    assert economics.net_margin_percentage.quantize(Decimal("0.01")) == Decimal("30.00")


def test_quantity_scales_costs_and_revenue() -> None:
    inputs = EconomicsInputs(
        item_cost=Decimal("10"),
        shipping_cost=Decimal("2"),
        duty_rate=Decimal("0"),
        vat_rate=Decimal("0"),
        fx_rate=Decimal("0"),
        sell_price=Decimal("30"),
        commission_rate=Decimal("0.10"),
        payment_rate=Decimal("0"),
        payment_fixed=Decimal("0"),
        listing_fee=Decimal("0"),
        return_buffer_rate=Decimal("0"),
        quantity=3,
    )
    economics = compute_unit_economics(inputs)
    assert economics.total_landed_cost == Decimal("36.00")
    assert economics.platform_fees == Decimal("9.00")
    assert economics.net_profit == Decimal("45.00")


def test_required_sell_price_meets_minimum_profit() -> None:
    fees = _fees()
    required = required_sell_price(
        landed_cost=Decimal("110"),
        fees=fees,
        return_buffer_rate=Decimal("0.03"),
        min_net_profit=Decimal("10"),
    )
    assert required == Decimal("141.18")
    economics = compute_unit_economics(
        EconomicsInputs(
            item_cost=Decimal("100"),
            shipping_cost=Decimal("10"),
            duty_rate=Decimal("0"),
            vat_rate=Decimal("0"),
            fx_rate=Decimal("0"),
            sell_price=required,
            commission_rate=fees.commission_rate,
            payment_rate=fees.payment_processing_rate,
            payment_fixed=fees.payment_processing_fixed,
            listing_fee=fees.listing_fee,
            return_buffer_rate=Decimal("0.03"),
        )
    )
    assert economics.net_profit >= Decimal("10")


def test_required_sell_price_returns_none_when_fees_consume_revenue() -> None:
    fees = FeeSchedule(
        commission_rate=Decimal("0.6"),
        payment_processing_rate=Decimal("0.2"),
    )
    assert (
        required_sell_price(
            Decimal("10"), fees, Decimal("0.25"), Decimal("1")
        )
        is None
    )


def _product(ships_from: str, duty_rate: str = "0.10") -> Product:
    offer = SourceOffer(
        market="ebay",
        price=Decimal("50"),
        shipping_cost=Decimal("5"),
        seller_name="Seller",
        seller_rating=97,
        completed_orders=100,
        stock=10,
        estimated_delivery_days=5,
        ships_from=ships_from,
    )
    return Product(
        sku="SKU-1",
        upc="123",
        mpn="MPN-1",
        title="Item",
        brand="Brand",
        category="electronics",
        duty_rate=Decimal(duty_rate),
        offers=[offer],
        benchmarks=[
            DestinationBenchmarkInput(
                market="onbuy", price=100, monthly_sales=1, competition_seller_count=1
            )
        ],
    )


def _destination(vat_rate: str = "0") -> MarketProfile:
    return MarketProfile(
        slug="onbuy",
        platform_name="OnBuy",
        role="Destination",
        url="https://onbuy.simulation.invalid",
        fees=_fees(),
        supported_regions=["US"],
        currencies=["USD"],
        vat_rate=Decimal(vat_rate),
        dropshipping_policy_notes="simulated",
    )


def _benchmark() -> Benchmark:
    return Benchmark(
        market="onbuy",
        sku="SKU-1",
        upc="123",
        title="Item",
        category="electronics",
        condition="new",
        price=Decimal("100"),
        currency="USD",
        monthly_sales=1,
        competition_seller_count=1,
        url="https://onbuy.simulation.invalid/ip/SKU-1",
    )


def test_domestic_shipment_has_no_duty() -> None:
    settings = Settings()
    economics = estimate_economics(
        _product("US"), _product("US").offers[0], _benchmark(), _destination(), settings
    )
    assert economics.import_duty == Decimal("0.00")


def test_cross_border_shipment_applies_duty_and_vat() -> None:
    settings = Settings()
    product = _product("CN")
    economics = estimate_economics(
        product, product.offers[0], _benchmark(), _destination(vat_rate="0.20"), settings
    )
    # (50 + 5) * 0.10 duty = 5.50; VAT on 60.50 = 12.10
    assert economics.import_duty == Decimal("5.50")
    assert economics.vat_tax == Decimal("12.10")
    assert economics.total_landed_cost == Decimal("72.60")


def test_build_inputs_can_reprice() -> None:
    settings = Settings()
    product = _product("US")
    inputs = build_economics_inputs(
        product,
        product.offers[0],
        _benchmark(),
        _destination(),
        settings,
        sell_price=Decimal("120"),
    )
    assert inputs.sell_price == Decimal("120")
