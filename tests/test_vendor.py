from __future__ import annotations

from decimal import Decimal

import pytest

from merchant_agent.config import Settings
from merchant_agent.errors import InvalidOrder
from merchant_agent.events import EventLog
from merchant_agent.orchestrator import MerchantPipeline
from merchant_agent.state import StateStore


def _listing(published, sku: str):
    return next(item for item in published.listings if item.internal_sku == sku)


def test_publish_produces_active_listings(published) -> None:
    assert len(published.listings) == 6
    assert not published.blocked
    for listing in published.listings:
        assert listing.status == "Active"
        assert listing.quantity > 0
        assert ".simulation.invalid/ip/" in listing.destination_url
        assert listing.destination_url.startswith("https://onbuy.simulation.invalid/")
        assert listing.max_buy_price > 0
        assert listing.handling_time_days >= 3
        assert "independent resale listing" in listing.description
        assert listing.source_url.endswith(".invalid/item/" + listing.source_sku)


def test_publish_respects_price_ceiling(published) -> None:
    for listing in published.listings:
        ceiling = (listing.source_total_at_publish * Decimal("1.05")).quantize(Decimal("0.01"))
        assert listing.max_buy_price <= ceiling + Decimal("0.01")


def test_publish_requests_approval_for_review_and_expensive_listings(
    pipeline: MerchantPipeline, published
) -> None:
    requests = pipeline.events.find("APPROVAL_REQUIRED")
    assert len(requests) == 3
    subjects = {request["data"]["subject"] for request in requests}
    assert subjects == {
        "OPP-SRC-1002-ONBUY",
        "OPP-SRC-1005-ONBUY",
        "OPP-SRC-1007-ONBUY",
    }
    assert all(decision.approved for decision in pipeline.gate.decisions)
    assert _listing(published, "SRC-1002").listed_price == Decimal("319.00")


def test_deny_policy_blocks_review_and_oversized_listings(
    settings: Settings, tmp_path
) -> None:
    denied = settings.model_copy(update={"approval_policy": "deny"})
    pipeline = MerchantPipeline(
        denied,
        events=EventLog(tmp_path / "deny-events.jsonl"),
        state=StateStore(tmp_path / "deny-state"),
    )
    result = pipeline.publish(pipeline.merchandise(pipeline.discover().market_pairs[0]))
    assert {item.internal_sku for item in result.listings} == {
        "SRC-1001",
        "SRC-1003",
        "SRC-1006",
    }
    assert {item["opportunity_id"] for item in result.blocked} == {
        "OPP-SRC-1002-ONBUY",
        "OPP-SRC-1005-ONBUY",
        "OPP-SRC-1007-ONBUY",
    }
    assert sum(1 for decision in pipeline.gate.decisions if not decision.approved) == 3


def test_capture_order_uses_listing_ceiling(
    pipeline: MerchantPipeline, published, customer
) -> None:
    listing = _listing(published, "SRC-1001")
    order = pipeline.vendor.capture_order(listing, "TEST-ORD-1", customer)
    assert order.max_buy_price == listing.max_buy_price
    assert order.payment_status == "PAID"
    assert order.source_market == "ebay"
    assert order.suppress_invoice is True
    assert order.quantity == 1


def test_sync_marks_out_of_stock_listing_paused(
    pipeline: MerchantPipeline, published
) -> None:
    listing = _listing(published, "SRC-1007")
    world = pipeline.registry.require_world()
    world.set_stock("SRC-1007", "ebay", 2)
    events = pipeline.sync([listing])
    assert events[0].action == "PAUSED"
    assert events[0].new_quantity == 0
    assert "stock depth" in events[0].reason


def test_sync_pauses_on_margin_erosion(pipeline: MerchantPipeline, published) -> None:
    listing = _listing(published, "SRC-1001")
    world = pipeline.registry.require_world()
    world.set_price("SRC-1001", "ebay", Decimal("500"))
    events = pipeline.sync([listing])
    assert events[0].action == "PAUSED"
    assert "protected ceiling" in events[0].reason


def test_sync_reprices_when_source_cost_rises(pipeline: MerchantPipeline, published) -> None:
    listing = _listing(published, "SRC-1001")
    world = pipeline.registry.require_world()
    world.set_price("SRC-1001", "ebay", Decimal("92"))
    cheap = listing.model_copy(update={"benchmark_price": Decimal("110")})
    events = pipeline.sync([cheap])
    assert events[0].action == "UPDATED"
    assert Decimal("110") <= events[0].new_price <= Decimal("120")
    assert events[0].new_quantity == 42


def test_sync_leaves_unchanged_listing_alone(pipeline: MerchantPipeline, published) -> None:
    events = pipeline.sync([_listing(published, "SRC-1001")])
    assert events[0].action == "UNCHANGED"


def test_capture_order_rejects_inactive_listing(
    customer, pipeline: MerchantPipeline, published
) -> None:
    listing = _listing(published, "SRC-1001").model_copy(update={"status": "Paused"})
    with pytest.raises(InvalidOrder):
        pipeline.vendor.capture_order(listing, "X-1", customer)


def test_tracking_upload_requires_shipped_receipt(
    pipeline: MerchantPipeline, published, customer
) -> None:
    listing = _listing(published, "SRC-1001")
    order = pipeline.vendor.capture_order(listing, "TRACK-1", customer)
    receipt = pipeline.buyer.fulfill(order)
    event = pipeline.vendor.upload_tracking(order, receipt)
    assert event.event_type == "TRACKING_UPLOADED"
    assert pipeline.events.find("TRACKING_UPLOADED")


class _FailingCopywriter:
    def listing_copy(self, *_args, **_kwargs):
        raise RuntimeError("copy provider unavailable")


def test_vendor_falls_back_when_copywriter_fails(
    pipeline: MerchantPipeline, dossier
) -> None:
    pipeline.vendor.copywriter = _FailingCopywriter()
    result = pipeline.publish(dossier)
    assert len(result.listings) == 6
    assert pipeline.events.find("COPYWRITER_FALLBACK")
    assert "independent resale listing" in result.listings[0].description
