from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from merchant_agent.config import Settings
from merchant_agent.events import EventLog
from merchant_agent.orchestrator import MerchantPipeline
from merchant_agent.schemas import ShippingAddress
from merchant_agent.state import StateStore


def _listing(published, sku: str):
    return next(item for item in published.listings if item.internal_sku == sku)


def _order(pipeline, published, customer, order_id: str, sku: str = "SRC-1001"):
    listing = _listing(published, sku)
    return pipeline.vendor.capture_order(listing, order_id, customer)


def test_happy_path_purchases_and_returns_tracking(
    pipeline: MerchantPipeline, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-1")
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status == "SHIPPED"
    assert receipt.exception_reason is None
    assert receipt.source_order_details is not None
    assert receipt.source_order_details.source_market == "eBay UK"
    assert receipt.source_order_details.actual_total_paid == Decimal("89.99")
    assert receipt.tracking is not None
    assert receipt.tracking.tracking_number.startswith("SIMEBA")
    assert pipeline.state.get_purchase("TEST-ORD-1") is not None
    assert pipeline.events.find("ORDER_FULFILLED")


def test_second_fulfillment_is_an_idempotent_replay(
    pipeline: MerchantPipeline, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-2")
    first = pipeline.buyer.fulfill(order)
    second = pipeline.buyer.fulfill(order)
    assert second.idempotent_replay is True
    assert second.source_order_details.source_order_id == first.source_order_details.source_order_id
    assert len(pipeline.events.find("ORDER_FULFILLED")) == 1
    assert pipeline.events.find("ORDER_IDEMPOTENT_REPLAY")


def test_idempotency_survives_a_new_pipeline_instance(
    pipeline: MerchantPipeline, settings: Settings, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-3")
    first = pipeline.buyer.fulfill(order)
    restarted = MerchantPipeline(settings, state=pipeline.state, events=EventLog())
    replay = restarted.buyer.fulfill(order)
    assert replay.idempotent_replay is True
    assert replay.source_order_details.source_order_id == first.source_order_details.source_order_id


def test_price_spike_halts_before_purchase(
    pipeline: MerchantPipeline, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-4")
    world = pipeline.registry.require_world()
    world.set_price("SRC-1001", "ebay", Decimal("300"))
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status == "EXCEPTION_HALTED"
    assert receipt.exception_reason == "PRICE_SPIKE"
    assert pipeline.state.get_purchase("TEST-ORD-4") is None
    assert pipeline.events.find("ORDER_EXCEPTION")


def test_out_of_stock_halts_before_purchase(
    pipeline: MerchantPipeline, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-5")
    pipeline.registry.require_world().set_stock("SRC-1001", "ebay", 0)
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status == "EXCEPTION_HALTED"
    assert receipt.exception_reason == "OUT_OF_STOCK"
    assert pipeline.state.get_purchase("TEST-ORD-5") is None


def test_unpaid_order_is_rejected(
    pipeline: MerchantPipeline, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-6")
    unpaid = order.model_copy(update={"payment_status": "PENDING"})
    receipt = pipeline.buyer.fulfill(unpaid)
    assert receipt.exception_reason == "PAYMENT_NOT_CLEARED"


def test_address_validation_blocks_unsupported_country(
    pipeline: MerchantPipeline, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-7")
    bad_address = ShippingAddress(
        full_name="Casey Rivera",
        address_line_1="1 Fixture Street",
        city="Tokyo",
        state_province="TK",
        postal_code="1000001",
        country_code="JP",
    )
    receipt = pipeline.buyer.fulfill(order.model_copy(update={"shipping_address": bad_address}))
    assert receipt.exception_reason == "ADDRESS_NOT_SUPPORTED"


def test_purchase_approval_denied(
    settings: Settings, tmp_path: Path, customer
) -> None:
    guarded = settings.model_copy(
        update={
            "approval_policy": "deny",
            "auto_purchase_limit": Decimal("1"),
        }
    )
    pipeline = MerchantPipeline(
        guarded,
        events=EventLog(tmp_path / "buyer-events.jsonl"),
        state=StateStore(tmp_path / "buyer-state"),
    )
    dossier = pipeline.merchandise(pipeline.discover().market_pairs[0])
    published = pipeline.publish(dossier)
    order = _order(pipeline, published, customer, "TEST-ORD-8")
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.exception_reason == "APPROVAL_DENIED"
    assert pipeline.state.get_purchase("TEST-ORD-8") is None
    assert any(not decision.approved for decision in pipeline.gate.decisions)


def test_buyer_uses_live_quote_not_catalog_price(
    pipeline: MerchantPipeline, published, customer
) -> None:
    order = _order(pipeline, published, customer, "TEST-ORD-9")
    world = pipeline.registry.require_world()
    world.set_price("SRC-1001", "ebay", Decimal("70"))
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status == "SHIPPED"
    assert receipt.source_order_details.actual_total_paid == Decimal("70.00")


def test_buyer_blocks_when_daily_spend_limit_is_exceeded(
    pipeline, published, customer
) -> None:
    pipeline.settings.mode = "live"
    pipeline.settings.initial_investment_daily_limit = Decimal("1")
    pipeline.settings.initial_investment_monthly_limit = Decimal("1")
    listing = _listing(published, "SRC-1001")
    order = pipeline.vendor.capture_order(listing, "CONTROL-ORD-1", customer)
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status == "EXCEPTION_HALTED"
    assert receipt.exception_reason == "DAILY_SPEND_LIMIT"
    assert pipeline.state.get_purchase("CONTROL-ORD-1") is None
