from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from merchant_agent.config import Settings
from merchant_agent.events import EventLog
from merchant_agent.legal import LegalChecker
from merchant_agent.orchestrator import MerchantPipeline
from merchant_agent.schemas import ShippingAddress
from merchant_agent.state import StateStore


def _settings(tmp_path: Path, **overrides) -> Settings:
    data = {
        "state_dir": tmp_path / "state",
        "data_dir": tmp_path / "data",
        "output_dir": tmp_path / "runs",
        "simulation_seed": 3,
    }
    data.update(overrides)
    return Settings(**data)


def _de_address() -> ShippingAddress:
    return ShippingAddress(
        full_name="Casey Rivera",
        address_line_1="1 Fixture Strasse",
        city="Berlin",
        state_province="Berlin",
        postal_code="10115",
        country_code="DE",
        phone="+49 30 123456",
    )


def test_uk_domestic_electronics_is_cleared_with_uk_obligations(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess("electronics", "GB")
    assert assessment.status == "Cleared"
    assert assessment.cross_border is False
    assert assessment.customs_required is False
    assert assessment.consumer_cancellation_days == 14
    assert any("UKCA" in requirement for requirement in assessment.requirements)
    assert any("UK VAT" in requirement for requirement in assessment.requirements)
    assert any("UK GDPR" in requirement for requirement in assessment.requirements)


def test_cross_border_us_requires_review_and_customs(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess("electronics", "US")
    assert assessment.status == "Requires Review"
    assert assessment.cross_border is True
    assert assessment.customs_required is True
    assert assessment.consumer_cancellation_days == 0
    assert any("importer of record" in requirement for requirement in assessment.requirements)
    assert any("CBP" in requirement for requirement in assessment.requirements)
    assert any("state privacy" in requirement for requirement in assessment.requirements)


def test_eu_cross_border_adds_gpsr_and_cancellation(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess("home", "DE")
    assert assessment.status == "Requires Review"
    assert assessment.cross_border is True
    assert assessment.consumer_cancellation_days == 14
    assert assessment.responsible_person_required is True
    assert any("General Product Safety Regulation" in item for item in assessment.requirements)
    assert any("IOSS" in item for item in assessment.requirements)


def test_sanctioned_destination_is_blocked(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess("home", "RU")
    assert assessment.status == "Blocked"
    assert any("denied-destination" in note for note in assessment.notes)


def test_cross_border_can_be_disabled(tmp_path: Path) -> None:
    settings = _settings(tmp_path, allow_cross_border_sales=False)
    assessment = LegalChecker(settings).assess("home", "US")
    assert assessment.status == "Blocked"
    assert any("disabled" in note for note in assessment.notes)


def test_legal_checks_can_be_disabled_explicitly(tmp_path: Path) -> None:
    settings = _settings(tmp_path, legal_checks_enabled=False)
    assessment = LegalChecker(settings).assess("batteries", "RU")
    assert assessment.status == "Cleared"
    assert assessment.requirements == []
    assert any("disabled" in note for note in assessment.notes)


def test_high_risk_category_requires_review_even_domestically(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess("toys", "GB")
    assert assessment.status == "Requires Review"
    assert assessment.responsible_person_required is True


def test_legal_assessment_is_attached_to_dossier(dossier) -> None:
    assert dossier.home_jurisdiction == "GB"
    assert dossier.currency == "GBP"
    by_sku = {item.identifiers.sku: item for item in dossier.opportunities}
    assert by_sku["SRC-1001"].legal.origin_jurisdiction == "GB"
    assert by_sku["SRC-1001"].legal.destination_jurisdiction == "GB"
    assert by_sku["SRC-1001"].legal.status == "Cleared"
    assert by_sku["SRC-1002"].legal.status == "Requires Review"  # brand-gated
    assert any(
        "Legal:" in note for note in by_sku["SRC-1001"].compliance_notes
    )


def test_buyer_blocks_cross_border_when_disabled(
    tmp_path: Path, dossier, published, customer
) -> None:
    settings = _settings(tmp_path, allow_cross_border_sales=False)
    pipeline = MerchantPipeline(
        settings,
        events=EventLog(tmp_path / "legal-events.jsonl"),
        state=StateStore(tmp_path / "legal-state"),
    )
    result = pipeline.publish(dossier)
    listing = next(item for item in result.listings if item.internal_sku == "SRC-1001")
    order = pipeline.vendor.capture_order(
        listing, "LEGAL-ORD-1", _de_address()
    )
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status == "EXCEPTION_HALTED"
    assert receipt.exception_reason == "LEGAL_BLOCKED"
    assert pipeline.state.get_purchase("LEGAL-ORD-1") is None


def test_cross_border_order_forces_legal_review(
    pipeline: MerchantPipeline, published, customer
) -> None:
    listing = next(item for item in published.listings if item.internal_sku == "SRC-1001")
    order = pipeline.vendor.capture_order(listing, "LEGAL-ORD-2", _de_address())
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status in ("PURCHASED", "SHIPPED")
    requests = pipeline.events.find("APPROVAL_REQUIRED")
    assert any(
        "cross-border/legal review" in request["data"]["reason"] for request in requests
    )
    decisions = [
        decision
        for decision in pipeline.gate.decisions
        if decision.action == "purchase_order"
        and decision.subject == "LEGAL-ORD-2"
    ]
    assert decisions and decisions[0].approved


def test_deny_policy_blocks_cross_border_legal_review(
    settings: Settings, tmp_path: Path, dossier, published
) -> None:
    denied = settings.model_copy(
        update={"approval_policy": "deny", "auto_purchase_limit": Decimal("10000")}
    )
    pipeline = MerchantPipeline(
        denied,
        events=EventLog(tmp_path / "deny-legal-events.jsonl"),
        state=StateStore(tmp_path / "deny-legal-state"),
    )
    result = pipeline.publish(dossier)
    listing = next(
        item for item in result.listings if item.internal_sku == "SRC-1001"
    )
    order = pipeline.vendor.capture_order(listing, "LEGAL-ORD-3", _de_address())
    receipt = pipeline.buyer.fulfill(order)
    assert receipt.fulfillment_status == "EXCEPTION_HALTED"
    assert receipt.exception_reason == "APPROVAL_DENIED"
    assert pipeline.state.get_purchase("LEGAL-ORD-3") is None


def test_import_from_abroad_requires_customs_even_for_gb_sale(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess(
        "electronics", "GB", origin_country="CN"
    )
    assert assessment.status == "Requires Review"
    assert assessment.cross_border is False
    assert assessment.customs_required is True
    assert any("Import declaration from CN" in item for item in assessment.requirements)
    assert any("goods originate in CN" in note for note in assessment.notes)


def test_uk_domestic_gb_origin_has_no_customs(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess(
        "electronics", "GB", origin_country="GB"
    )
    assert assessment.status == "Cleared"
    assert assessment.customs_required is False


def test_china_source_is_allowed_and_requires_import_review(tmp_path: Path) -> None:
    assessment = LegalChecker(_settings(tmp_path)).assess(
        "electronics", "GB", origin_country="CN"
    )
    assert assessment.status == "Requires Review"
    assert assessment.customs_required is True
    assert any("Chinese source" in note for note in assessment.notes)
    assert any("Chinese source-market export" in item for item in assessment.requirements)


def test_temu_is_a_supported_chinese_source_market() -> None:
    from merchant_agent.adapters.registry import AdapterRegistry
    from merchant_agent.config import Settings

    settings = Settings()
    registry = AdapterRegistry(settings)
    market = registry.market("temu")
    assert market.is_source and not market.is_destination
    assert market.supported_regions[0] == "CN"
    assert "CN" in market.supported_regions
