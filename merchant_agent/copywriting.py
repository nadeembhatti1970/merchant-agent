"""Listing copy generation.

``TemplateCopywriter`` produces original copy from factual product attributes.
It never copies marketplace marketing text or brand prose, and it discloses
that the listing is an independent resale listing. A live deployment can swap
in an LLM-backed copywriter by implementing the same ``listing_copy`` method.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .marketdata import MarketProfile
from .schemas import Opportunity


@dataclass(frozen=True)
class ListingCopy:
    title: str
    description: str


class Copywriter(Protocol):
    def listing_copy(
        self,
        opportunity: Opportunity,
        destination: MarketProfile,
        handling_time_days: int,
        quantity: int,
    ) -> ListingCopy: ...


class TemplateCopywriter:
    MAX_TITLE = 140

    def listing_copy(
        self,
        opportunity: Opportunity,
        destination: MarketProfile,
        handling_time_days: int,
        quantity: int,
    ) -> ListingCopy:
        condition = opportunity.condition.strip().lower()
        condition_label = "New" if condition == "new" else condition.title()
        title = (
            f"{opportunity.product_title} - {condition_label} Condition, "
            f"Tested & Ready to Ship"
        )
        title = title[: self.MAX_TITLE].strip()

        bullets = [
            f"Item: {opportunity.product_title}",
            f"Condition: {condition_label}",
            f"Quantity available: {quantity}",
            f"Brand: {opportunity.brand}; authentic item from an independent supplier.",
            "Includes the item only unless otherwise stated above; accessories are not included.",
            f"Handling time: {handling_time_days} business day(s) before dispatch.",
            "Packaging is plain and unbranded to protect the item in transit.",
        ]
        description = (
            f"{opportunity.product_title}\n\n"
            "Product details\n"
            + "\n".join(f"- {line}" for line in bullets)
            + "\n\n"
            "Shipping & returns\n"
            "- Tracking is uploaded as soon as the carrier accepts the parcel.\n"
            "- Returns are accepted in accordance with the marketplace return policy; "
            "items must be returned in the condition received.\n\n"
            f"Disclosure\nThis is an independent resale listing on "
            f"{destination.platform_name}. It is not affiliated with, sponsored by, "
            f"or endorsed by {opportunity.brand} or the brand owner.\n"
        )
        return ListingCopy(title=title, description=description)
