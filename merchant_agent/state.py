"""Durable state: listings, purchases (idempotency), and approvals.

State is stored as small JSON documents under a run-independent directory so
retries and restarts cannot double-purchase an item. Writes are atomic
(temp file + rename).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .jsonio import read_json, write_json
from .schemas import ApprovalDecision, FulfillmentReceipt, Listing


class StateStore:
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._listings_path = self.root / "listings.json"
        self._purchases_path = self.root / "purchases.json"
        self._revenue_path = self.root / "revenue.json"
        self._approvals_path = self.root / "approvals.json"

    # -- generic helpers ----------------------------------------------------
    def _read(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        return read_json(path)

    def _write(self, path: Path, value: Any) -> None:
        write_json(path, value)

    # -- listings -----------------------------------------------------------
    def save_listing(self, listing: Listing) -> None:
        data = self._read(self._listings_path, {})
        data[listing.internal_sku] = listing.model_dump(mode="python")
        self._write(self._listings_path, data)

    def get_listing(self, internal_sku: str) -> Listing | None:
        data = self._read(self._listings_path, {})
        record = data.get(internal_sku)
        return Listing.model_validate(record) if record else None

    def listings(self) -> list[Listing]:
        data = self._read(self._listings_path, {})
        return [Listing.model_validate(record) for record in data.values()]

    # -- purchases / idempotency -------------------------------------------
    def get_purchase(self, destination_order_id: str) -> dict[str, Any] | None:
        data = self._read(self._purchases_path, {})
        return data.get(destination_order_id)

    def get_receipt(self, destination_order_id: str) -> FulfillmentReceipt | None:
        record = self.get_purchase(destination_order_id)
        if not record:
            return None
        receipt_data = record.get("receipt")
        return FulfillmentReceipt.model_validate(receipt_data) if receipt_data else None

    def purchases(self) -> list[dict[str, Any]]:
        """Return purchase records keyed by destination order id."""
        return [
            {"destination_order_id": key, **record}
            for key, record in self._read(self._purchases_path, {}).items()
        ]

    # -- booked destination revenue (for revenue-based purchase limits) ------
    def record_revenue(
        self,
        destination_order_id: str,
        amount: Any,
        currency: str,
        recognized_at: Any,
    ) -> bool:
        """Record the destination sale once; retries must not double-count."""
        data = self._read(self._revenue_path, {})
        if destination_order_id in data:
            return False
        data[destination_order_id] = {
            "amount": amount,
            "currency": currency,
            "recognized_at": recognized_at,
        }
        self._write(self._revenue_path, data)
        return True

    def revenue(self) -> list[dict[str, Any]]:
        return [
            {"destination_order_id": key, **record}
            for key, record in self._read(self._revenue_path, {}).items()
        ]

    def record_purchase(
        self,
        destination_order_id: str,
        source_order_id: str,
        receipt: FulfillmentReceipt,
    ) -> bool:
        """Record a purchase. Returns False when the key already exists."""
        data = self._read(self._purchases_path, {})
        if destination_order_id in data:
            return False
        data[destination_order_id] = {
            "source_order_id": source_order_id,
            "receipt": receipt.model_dump(mode="python"),
        }
        self._write(self._purchases_path, data)
        return True

    # -- approvals ----------------------------------------------------------
    def record_approval(self, decision: ApprovalDecision) -> None:
        data = self._read(self._approvals_path, [])
        data.append(decision.model_dump(mode="python"))
        self._write(self._approvals_path, data)

    def approvals(self) -> list[ApprovalDecision]:
        data = self._read(self._approvals_path, [])
        return [ApprovalDecision.model_validate(record) for record in data]
