from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from merchant_agent.config import Settings
from merchant_agent.purchase_controls import (
    CURRENCY_NOT_SUPPORTED,
    DAILY_PURCHASE_LIMIT,
    DAILY_SPEND_LIMIT,
    MONTHLY_SPEND_LIMIT,
    OPEN_EXPOSURE_LIMIT,
    PURCHASES_DISABLED,
    PurchaseController,
)
from merchant_agent.schemas import FulfillmentReceipt, SourceOrderDetails
from merchant_agent.state import StateStore


def _settings(tmp_path: Path, **overrides) -> Settings:
    data = {
        "mode": "live",
        "state_dir": tmp_path / "state",
        "data_dir": tmp_path / "data",
        "output_dir": tmp_path / "runs",
        "currency": "GBP",
        "purchases_enabled": True,
        "initial_investment_daily_limit": Decimal("7"),
        "initial_investment_monthly_limit": Decimal("50"),
        "revenue_daily_spend_percentage": Decimal("50"),
        "revenue_monthly_spend_percentage": Decimal("80"),
        "max_open_exposure": Decimal("300"),
        "max_daily_purchases": 3,
        "exposure_window_days": 30,
    }
    data.update(overrides)
    return Settings(**data)


def _receipt(order_id: str, amount: str, at: datetime) -> FulfillmentReceipt:
    return FulfillmentReceipt(
        destination_order_id=order_id,
        fulfillment_status="PURCHASED",
        source_order_details=SourceOrderDetails(
            source_market="eBay UK",
            source_order_id=f"SRC-{order_id}",
            actual_total_paid=Decimal(amount),
            currency="GBP",
            estimated_delivery_date=date.today(),
            purchased_at=at,
        ),
        fulfilled_at=at,
    )


def _record(state: StateStore, order_id: str, amount: str, at: datetime) -> None:
    state.record_purchase(order_id, f"SRC-{order_id}", _receipt(order_id, amount, at))


def test_initial_investment_budget_allows_small_purchase(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    state = StateStore(settings.state_dir)
    decision = PurchaseController(settings, state).evaluate(Decimal("5"), "GBP")
    assert decision.allowed
    assert decision.daily_limit == Decimal("7.00")
    assert decision.monthly_limit == Decimal("50.00")


def test_initial_daily_limit_blocks(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    state = StateStore(settings.state_dir)
    _record(state, "ORD-1", "6", datetime.now(UTC))
    decision = PurchaseController(settings, state).evaluate(Decimal("2"), "GBP")
    assert not decision.allowed
    assert decision.reason == DAILY_SPEND_LIMIT
    assert "projected daily" in decision.detail


def test_initial_monthly_limit_blocks(tmp_path: Path) -> None:
    settings = _settings(tmp_path, initial_investment_daily_limit=Decimal("1000"))
    state = StateStore(settings.state_dir)
    _record(state, "ORD-2", "49", datetime.now(UTC) - timedelta(days=1))
    decision = PurchaseController(settings, state).evaluate(Decimal("2"), "GBP")
    assert not decision.allowed
    assert decision.reason == MONTHLY_SPEND_LIMIT


def test_revenue_percentage_extends_daily_limit(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    state = StateStore(settings.state_dir)
    now = datetime.now(UTC)
    state.record_revenue("SALE-1", Decimal("100"), "GBP", now)
    controller = PurchaseController(settings, state)
    allowed = controller.evaluate(Decimal("55"), "GBP", now=now)
    assert allowed.allowed
    assert allowed.daily_limit == Decimal("57.00")
    blocked = controller.evaluate(Decimal("58"), "GBP", now=now)
    assert not blocked.allowed
    assert blocked.reason == DAILY_SPEND_LIMIT


def test_revenue_percentage_extends_monthly_limit(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        initial_investment_daily_limit=Decimal("1000"),
    )
    state = StateStore(settings.state_dir)
    now = datetime.now(UTC)
    state.record_revenue("SALE-2", Decimal("100"), "GBP", now)
    decision = PurchaseController(settings, state).evaluate(
        Decimal("120"), "GBP", now=now
    )
    assert decision.allowed
    assert decision.monthly_limit == Decimal("130.00")


def test_open_exposure_limit_blocks(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        initial_investment_daily_limit=Decimal("1000"),
        initial_investment_monthly_limit=Decimal("1000"),
        max_open_exposure=Decimal("100"),
    )
    state = StateStore(settings.state_dir)
    _record(state, "ORD-3", "90", datetime.now(UTC) - timedelta(days=5))
    decision = PurchaseController(settings, state).evaluate(Decimal("20"), "GBP")
    assert not decision.allowed
    assert decision.reason == OPEN_EXPOSURE_LIMIT


def test_daily_purchase_count_blocks(tmp_path: Path) -> None:
    settings = _settings(tmp_path, max_daily_purchases=1)
    state = StateStore(settings.state_dir)
    _record(state, "ORD-4", "1", datetime.now(UTC))
    decision = PurchaseController(settings, state).evaluate(Decimal("1"), "GBP")
    assert not decision.allowed
    assert decision.reason == DAILY_PURCHASE_LIMIT


def test_purchases_can_be_disabled(tmp_path: Path) -> None:
    settings = _settings(tmp_path, purchases_enabled=False)
    state = StateStore(settings.state_dir)
    decision = PurchaseController(settings, state).evaluate(Decimal("1"), "GBP")
    assert not decision.allowed
    assert decision.reason == PURCHASES_DISABLED


def test_currency_mismatch_blocks_without_fx(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    state = StateStore(settings.state_dir)
    decision = PurchaseController(settings, state).evaluate(Decimal("10"), "USD")
    assert not decision.allowed
    assert decision.reason == CURRENCY_NOT_SUPPORTED


def test_simulation_bypasses_real_money_controls(tmp_path: Path) -> None:
    settings = _settings(tmp_path, mode="simulation")
    state = StateStore(settings.state_dir)
    decision = PurchaseController(settings, state).evaluate(Decimal("1000"), "GBP")
    assert decision.allowed
    assert "simulation" in decision.detail
