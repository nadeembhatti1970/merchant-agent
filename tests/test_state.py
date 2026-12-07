from __future__ import annotations

from datetime import UTC, datetime

from merchant_agent.schemas import FulfillmentReceipt


def _receipt(order_id: str = "ORD-1") -> FulfillmentReceipt:
    return FulfillmentReceipt(
        destination_order_id=order_id,
        fulfillment_status="PURCHASED",
        fulfilled_at=datetime.now(UTC),
    )


def test_listing_round_trip(state, published) -> None:
    listing = published.listings[0]
    state.save_listing(listing)
    loaded = state.get_listing(listing.internal_sku)
    assert loaded is not None
    assert loaded.destination_listing_id == listing.destination_listing_id
    assert loaded.listed_price == listing.listed_price
    assert len(state.listings()) == 1


def test_purchase_idempotency(state) -> None:
    receipt = _receipt()
    assert state.record_purchase("ORD-1", "SRC-ORD-1", receipt) is True
    assert state.record_purchase("ORD-1", "SRC-ORD-2", receipt) is False
    stored = state.get_receipt("ORD-1")
    assert stored is not None
    assert stored.destination_order_id == "ORD-1"
    purchase = state.get_purchase("ORD-1")
    assert purchase["source_order_id"] == "SRC-ORD-1"


def test_missing_purchase_returns_none(state) -> None:
    assert state.get_purchase("MISSING") is None
    assert state.get_receipt("MISSING") is None


def test_files_are_created_atomically(state, published) -> None:
    state.save_listing(published.listings[0])
    assert (state.root / "listings.json").exists()
    assert not list(state.root.glob("*.tmp"))
