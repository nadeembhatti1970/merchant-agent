"""Purchase spending controls.

Two budgets are combined:

* an initial-investment budget (hard cash limits), and
* a revenue-linked budget, expressed as a percentage of booked destination
  revenue for the day/month.

The controller is enforced before any source checkout. Simulation mode bypasses
real-money controls because it does not spend funds; live mode fails closed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from .config import Settings
from .money import dec, money
from .state import StateStore

PURCHASES_DISABLED = "PURCHASES_DISABLED"
CURRENCY_NOT_SUPPORTED = "CURRENCY_NOT_SUPPORTED"
DAILY_PURCHASE_LIMIT = "DAILY_PURCHASE_LIMIT"
DAILY_SPEND_LIMIT = "DAILY_SPEND_LIMIT"
MONTHLY_SPEND_LIMIT = "MONTHLY_SPEND_LIMIT"
OPEN_EXPOSURE_LIMIT = "OPEN_EXPOSURE_LIMIT"


@dataclass(frozen=True)
class PurchaseDecision:
    allowed: bool
    reason: str | None
    detail: str
    spent_today: Decimal
    spent_month: Decimal
    revenue_today: Decimal
    revenue_month: Decimal
    daily_limit: Decimal
    monthly_limit: Decimal
    open_exposure: Decimal
    purchases_today: int


class PurchaseController:
    def __init__(self, settings: Settings, state: StateStore) -> None:
        self.settings = settings
        self.state = state

    def evaluate(
        self,
        amount: Decimal,
        currency: str,
        *,
        now: datetime | None = None,
    ) -> PurchaseDecision:
        now = now or datetime.now(UTC)
        amount = money(amount)
        spend = self._spend(self.state.purchases(), now)
        revenue = self._revenue(self.state.revenue(), now)
        daily_limit = money(
            self.settings.initial_investment_daily_limit
            + revenue["today"] * self.settings.revenue_daily_spend_percentage / 100
        )
        monthly_limit = money(
            self.settings.initial_investment_monthly_limit
            + revenue["month"] * self.settings.revenue_monthly_spend_percentage / 100
        )

        def decision(allowed: bool, reason: str | None, detail: str) -> PurchaseDecision:
            return PurchaseDecision(
                allowed=allowed,
                reason=reason,
                detail=detail,
                spent_today=spend["today"],
                spent_month=spend["month"],
                revenue_today=revenue["today"],
                revenue_month=revenue["month"],
                daily_limit=daily_limit,
                monthly_limit=monthly_limit,
                open_exposure=spend["exposure"],
                purchases_today=spend["count"],
            )

        if self.settings.mode != "live":
            return decision(
                True,
                None,
                "simulation mode: real-money purchase controls are not enforced",
            )
        if not self.settings.purchases_enabled:
            return decision(
                False,
                PURCHASES_DISABLED,
                "purchases are disabled by MERCHANT_AGENT_PURCHASES_ENABLED",
            )
        if currency.upper() != self.settings.currency.upper():
            return decision(
                False,
                CURRENCY_NOT_SUPPORTED,
                f"source quote is in {currency}; purchase limits are in "
                f"{self.settings.currency} and no FX conversion is configured",
            )
        if spend["count"] >= self.settings.max_daily_purchases:
            return decision(
                False,
                DAILY_PURCHASE_LIMIT,
                f"{spend['count']} purchases already made today; limit is "
                f"{self.settings.max_daily_purchases}",
            )
        projected_today = money(spend["today"] + amount)
        if projected_today > daily_limit:
            return decision(
                False,
                DAILY_SPEND_LIMIT,
                f"projected daily spend {projected_today:.2f} exceeds "
                f"{daily_limit:.2f} (initial "
                f"{self.settings.initial_investment_daily_limit:.2f} + "
                f"{self.settings.revenue_daily_spend_percentage}% of "
                f"{revenue['today']:.2f} revenue)",
            )
        projected_month = money(spend["month"] + amount)
        if projected_month > monthly_limit:
            return decision(
                False,
                MONTHLY_SPEND_LIMIT,
                f"projected monthly spend {projected_month:.2f} exceeds "
                f"{monthly_limit:.2f} (initial "
                f"{self.settings.initial_investment_monthly_limit:.2f} + "
                f"{self.settings.revenue_monthly_spend_percentage}% of "
                f"{revenue['month']:.2f} revenue)",
            )
        projected_exposure = money(spend["exposure"] + amount)
        if projected_exposure > self.settings.max_open_exposure:
            return decision(
                False,
                OPEN_EXPOSURE_LIMIT,
                f"projected open exposure {projected_exposure:.2f} exceeds "
                f"{self.settings.max_open_exposure:.2f} over "
                f"{self.settings.exposure_window_days} days",
            )
        return decision(True, None, "within purchase controls")

    def _spend(self, purchases: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
        today = money(0)
        month = money(0)
        exposure = money(0)
        count = 0
        cutoff = now - timedelta(days=self.settings.exposure_window_days)
        for record in purchases:
            receipt = record.get("receipt") or {}
            details = receipt.get("source_order_details") or {}
            paid = details.get("actual_total_paid")
            stamp = receipt.get("fulfilled_at")
            purchased_at = self._stamp(stamp)
            if paid is None or purchased_at is None:
                continue
            amount = money(dec(paid))
            if purchased_at.date() == now.date():
                today += amount
                count += 1
            if (purchased_at.year, purchased_at.month) == (now.year, now.month):
                month += amount
            if purchased_at >= cutoff:
                exposure += amount
        return {
            "today": money(today),
            "month": money(month),
            "exposure": money(exposure),
            "count": count,
        }

    def _revenue(self, records: list[dict[str, Any]], now: datetime) -> dict[str, Decimal]:
        today = money(0)
        month = money(0)
        for record in records:
            if str(record.get("currency", "")).upper() != self.settings.currency.upper():
                continue
            recognized_at = self._stamp(record.get("recognized_at"))
            if recognized_at is None:
                continue
            amount = money(dec(record.get("amount", 0)))
            if recognized_at.date() == now.date():
                today += amount
            if (recognized_at.year, recognized_at.month) == (now.year, now.month):
                month += amount
        return {"today": money(today), "month": money(month)}

    @staticmethod
    def _stamp(value: Any) -> datetime | None:
        if value is None:
            return None
        try:
            stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        return stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp
