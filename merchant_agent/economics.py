"""Unit economics for cross-market arbitrage.

The formula from ``SKILL.md`` is implemented literally::

    Net Profit = P_dest - (P_src + S_src + F_dest + T_fees + B_risk)

with duties/VAT/FX split out so a dossier explains *why* a margin exists.
All arithmetic is Decimal; every intermediate amount is quantized to cents.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from .config import Settings
from .marketdata import Benchmark, MarketProfile, Product, SourceOffer
from .money import ZERO, ceil_money, dec, money
from .schemas import UnitEconomics


@dataclass(frozen=True)
class EconomicsInputs:
    item_cost: Decimal
    shipping_cost: Decimal
    duty_rate: Decimal
    vat_rate: Decimal
    fx_rate: Decimal
    sell_price: Decimal
    commission_rate: Decimal
    payment_rate: Decimal
    payment_fixed: Decimal
    listing_fee: Decimal
    return_buffer_rate: Decimal
    quantity: int = 1


def compute_unit_economics(inputs: EconomicsInputs) -> UnitEconomics:
    quantity = inputs.quantity
    item_cost = money(inputs.item_cost * quantity)
    shipping = money(inputs.shipping_cost * quantity)
    dutiable_base = item_cost + shipping
    import_duty = money(dutiable_base * inputs.duty_rate)
    vat_tax = money((dutiable_base + import_duty) * inputs.vat_rate)
    fx_cost = money(dutiable_base * inputs.fx_rate)
    landed = item_cost + shipping + import_duty + vat_tax + fx_cost

    revenue = money(inputs.sell_price * quantity)
    platform_fees = money(revenue * inputs.commission_rate + inputs.listing_fee)
    payment_fees = money(revenue * inputs.payment_rate + inputs.payment_fixed)
    risk_buffer = money(revenue * inputs.return_buffer_rate)
    total_cost = landed + platform_fees + payment_fees + risk_buffer
    net_profit = money(revenue - total_cost)

    roi = (net_profit / total_cost * 100) if total_cost > ZERO else ZERO
    margin = (net_profit / revenue * 100) if revenue > ZERO else ZERO
    return UnitEconomics(
        source_price=item_cost,
        shipping_cost=shipping,
        import_duty=import_duty,
        vat_tax=vat_tax,
        fx_cost=fx_cost,
        total_landed_cost=money(landed),
        platform_fees=platform_fees,
        payment_fees=payment_fees,
        risk_buffer=risk_buffer,
        total_cost_of_sale=money(total_cost),
        net_profit=net_profit,
        roi_percentage=roi,
        net_margin_percentage=margin,
    )


def build_economics_inputs(
    product: Product,
    offer: SourceOffer,
    benchmark: Benchmark,
    destination: MarketProfile,
    settings: Settings,
    *,
    sell_price: Decimal | None = None,
) -> EconomicsInputs:
    cross_border = offer.ships_from not in destination.supported_regions
    duty_rate = product.duty_rate if cross_border else ZERO
    fx_rate = destination.fees.fx_spread_rate if offer.currency != benchmark.currency else ZERO
    return EconomicsInputs(
        item_cost=offer.price,
        shipping_cost=offer.shipping_cost,
        duty_rate=duty_rate,
        vat_rate=destination.vat_rate,
        fx_rate=fx_rate,
        sell_price=benchmark.price if sell_price is None else sell_price,
        commission_rate=destination.fees.commission_rate,
        payment_rate=destination.fees.payment_processing_rate,
        payment_fixed=destination.fees.payment_processing_fixed,
        listing_fee=destination.fees.listing_fee,
        return_buffer_rate=settings.return_buffer_rate,
    )


def estimate_economics(
    product: Product,
    offer: SourceOffer,
    benchmark: Benchmark,
    destination: MarketProfile,
    settings: Settings,
) -> UnitEconomics:
    """Cost a specific source offer against a destination benchmark."""
    return compute_unit_economics(build_economics_inputs(product, offer, benchmark, destination, settings))


def required_sell_price(
    landed_cost: Decimal,
    fees: object,
    return_buffer_rate: Decimal,
    min_net_profit: Decimal,
    *,
    quantity: int = 1,
) -> Decimal | None:
    """Lowest price that still clears ``min_net_profit`` after fees.

    ``fees`` is a :class:`~merchant_agent.marketdata.FeeSchedule`; it is typed
    loosely to keep this function usable from tests without importing models.
    Returns ``None`` when proportional fees consume 100% of revenue.
    """
    commission = dec(fees.commission_rate)
    payment = dec(fees.payment_processing_rate)
    fixed = dec(fees.payment_processing_fixed) + dec(fees.listing_fee)
    proportional = commission + payment + return_buffer_rate
    if proportional >= 1:
        return None
    numerator = dec(landed_cost) + fixed + dec(min_net_profit)
    return ceil_money(numerator / (Decimal(1) - proportional) / quantity)
