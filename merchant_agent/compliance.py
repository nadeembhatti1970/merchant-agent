"""Compliance gates.

The checks here are deliberately conservative and deterministic. They are a
*floor*, not a substitute for live verification: in live mode the agents must
still confirm gating, restricted-item policy, and resale authorization with
the marketplace APIs before publishing or purchasing.

Policy tables are configuration, not claims about current marketplace rules.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .marketdata import MarketProfile, Product
from .schemas import ComplianceStatus, RejectionCode

# Broad categories that are commonly restricted for cross-border resale.
PROHIBITED_CATEGORIES = {
    "batteries",
    "fragrance",
    "aerosols",
    "vapes",
    "alcohol",
    "weapons",
    "knives",
    "perishables",
    "prescription",
    "medical-devices",
    "hazmat",
}

# Conservative keyword scan for obvious hazmat/restricted listings.
PROHIBITED_KEYWORDS = (
    "lithium battery",
    "hazmat",
    "aerosol",
    "flammable",
    "e-liquid",
    "vape",
    "prescription",
    "firearm",
    "ammunition",
)


class ComplianceResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ComplianceStatus
    notes: list[str] = []
    blocked: bool = False
    reason_code: RejectionCode | None = None


class ComplianceChecker:
    """Evaluate a source product against a destination marketplace."""

    def evaluate(self, product: Product, destination: MarketProfile) -> ComplianceResult:
        notes: list[str] = []

        if product.prohibited:
            return ComplianceResult(
                status="Requires Review",
                notes=[product.prohibited_reason or "Item is flagged as prohibited."],
                blocked=True,
                reason_code="PROHIBITED_ITEM",
            )

        category = product.category.strip().lower()
        restricted = PROHIBITED_CATEGORIES | {
            item.strip().lower() for item in destination.restricted_categories
        }
        if category in restricted:
            return ComplianceResult(
                status="Requires Review",
                notes=[f"Category '{product.category}' is restricted on {destination.platform_name}."],
                blocked=True,
                reason_code="RESTRICTED_CATEGORY",
            )

        haystack = f"{product.title} {product.category}".lower()
        matched = next((word for word in PROHIBITED_KEYWORDS if word in haystack), None)
        if matched:
            return ComplianceResult(
                status="Requires Review",
                notes=[f"Listing text matches prohibited term '{matched}'."],
                blocked=True,
                reason_code="PROHIBITED_ITEM",
            )

        if product.ip_gated:
            notes.append(
                f"Brand '{product.brand}' may be gated on {destination.platform_name}; "
                "resale authorization must be verified before publishing."
            )

        if not destination.fees.dropshipping_allowed:
            notes.append(
                f"{destination.platform_name} policy does not formally permit retail "
                "drop-shipping; seller-of-record obligations apply."
            )

        if notes:
            return ComplianceResult(status="Requires Review", notes=notes)

        return ComplianceResult(status="Approved")
