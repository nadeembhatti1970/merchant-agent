from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from merchant_agent.jsonio import dumps, to_jsonable
from merchant_agent.schemas import (
    ApprovalDecision,
    Listing,
    OrderPayload,
    ShippingAddress,
)


def _address(**overrides):
    data = {
        "full_name": "Alex Morgan",
        "address_line_1": "100 Simulation Way",
        "city": "Springfield",
        "state_province": "IL",
        "postal_code": "62704",
        "country_code": "us",
        "phone": "+1-555-0101",
    }
    data.update(overrides)
    return ShippingAddress(**data)


def test_shipping_address_normalizes_country() -> None:
    assert _address().country_code == "US"
    with pytest.raises(ValidationError):
        _address(country_code="USA")
    with pytest.raises(ValidationError):
        _address(country_code="ZZ1")


def test_shipping_address_requires_core_fields() -> None:
    with pytest.raises(ValidationError):
        _address(full_name="")
    with pytest.raises(ValidationError):
        _address(postal_code="1")


def test_order_payload_rejects_bad_quantity_and_extra_fields() -> None:
    base = {
        "destination_order_id": "SIM-ORD-00001",
        "destination_listing_id": "WA-OPP-SRC-1001-ONBUY",
        "source_market": "ebay",
        "source_sku": "SRC-1001",
        "source_url": "https://ebay.simulation.invalid/item/SRC-1001",
        "quantity": 0,
        "max_buy_price": 100,
        "currency": "USD",
        "shipping_address": _address(),
        "payment_status": "PAID",
    }
    with pytest.raises(ValidationError):
        OrderPayload(**base)
    with pytest.raises(ValidationError):
        OrderPayload(**{**base, "quantity": 1, "unexpected": "field"})


def test_approval_decision_requires_amount_or_not() -> None:
    decision = ApprovalDecision(
        approval_id="APR-0001",
        action="purchase_order",
        subject="SIM-ORD-00001",
        amount=None,
        approved=False,
        approver="policy:deny",
        reason="blocked",
        decided_at=datetime.now(UTC),
    )
    assert decision.amount is None
    with pytest.raises(ValidationError):
        ApprovalDecision(
            approval_id="APR-0002",
            action="not_a_real_action",
            subject="x",
            amount=1,
            approved=True,
            approver="test",
            reason="bad action",
            decided_at=datetime.now(UTC),
        )


def test_jsonable_converts_decimal_and_dates() -> None:
    payload = to_jsonable(
        {
            "price": Decimal("10.12567"),
            "at": datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        }
    )
    assert payload["price"] == pytest.approx(10.1257)
    assert payload["at"] == "2026-01-02T03:04:05+00:00"
    assert "10.1257" in dumps({"price": Decimal("10.12567")})


def test_listing_extra_fields_are_forbidden() -> None:
    listing = {
        "internal_sku": "SRC-1",
        "destination_market": "onbuy",
        "destination_listing_id": "WA-X",
        "destination_url": "https://onbuy.simulation.invalid/ip/WA-X",
        "listed_price": 10,
        "currency": "USD",
        "status": "Active",
        "quantity": 1,
        "handling_time_days": 3,
        "title": "Title",
        "description": "Description",
        "source_market": "ebay",
        "source_sku": "SRC-1",
        "source_url": "https://ebay.simulation.invalid/item/SRC-1",
        "max_buy_price": 5,
        "benchmark_price": 10,
        "benchmark_monthly_sales": 10,
        "source_total_at_publish": 4,
        "landed_cost_at_publish": 4,
        "compliance_status": "Approved",
        "created_at": datetime.now(UTC),
    }
    with pytest.raises(ValidationError):
        Listing(**listing, unexpected="field")
    assert Listing(**listing).status == "Active"
