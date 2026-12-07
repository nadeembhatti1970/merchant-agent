from __future__ import annotations

from merchant_agent.adapters.registry import AdapterRegistry
from merchant_agent.agents.merchandiser import MerchandiserAgent
from merchant_agent.config import Settings
from merchant_agent.events import EventLog
from merchant_agent.orchestrator import MerchantPipeline


def test_dossier_matches_expected_opportunities(dossier) -> None:
    assert dossier.source_market == "eBay UK"
    assert dossier.destination_market == "OnBuy"
    assert len(dossier.opportunities) == 6
    assert len(dossier.rejections) == 5
    reasons = {rejection.reason_code for rejection in dossier.rejections}
    assert {
        "CONDITION_MISMATCH",
        "PRICE_VOLATILITY",
        "SUPPLIER_RATING_LOW",
        "PROHIBITED_ITEM",
    } <= reasons


def test_opportunities_are_sorted_by_profit_and_meet_thresholds(dossier) -> None:
    profits = [opportunity.unit_economics.net_profit for opportunity in dossier.opportunities]
    assert profits == sorted(profits, reverse=True)
    for opportunity in dossier.opportunities:
        assert opportunity.unit_economics.net_profit >= dossier.thresholds.min_net_profit
        assert opportunity.unit_economics.roi_percentage >= dossier.thresholds.min_roi_percentage
        assert opportunity.quantity_available >= dossier.thresholds.min_stock_depth
        assert opportunity.recommended_sell_price >= opportunity.destination_benchmark.target_sell_price
        assert opportunity.recommended_sell_price > 0


def test_identifiers_come_from_the_source_catalog(dossier, pipeline: MerchantPipeline) -> None:
    world = pipeline.registry.require_world()
    for opportunity in dossier.opportunities:
        product = world.product(opportunity.identifiers.sku)
        assert opportunity.identifiers.upc == product.upc
        assert opportunity.identifiers.mpn == product.mpn
        assert opportunity.product_title == product.title


def test_compliance_statuses_and_notes(dossier) -> None:
    by_sku = {item.identifiers.sku: item for item in dossier.opportunities}
    assert by_sku["SRC-1001"].compliance_status == "Approved"
    assert any("seller-of-record" in note for note in by_sku["SRC-1001"].compliance_notes)
    for sku in ("SRC-1002", "SRC-1005", "SRC-1007"):
        assert by_sku[sku].compliance_status == "Requires Review"
        assert by_sku[sku].compliance_notes


def test_category_filter_limits_catalog(dossier, pipeline: MerchantPipeline, pair) -> None:
    filtered = pipeline.merchandise(pair, categories=["home"])
    assert filtered.opportunities
    assert all(item.category == "home" for item in filtered.opportunities)
    assert all(
        item.reason_code == "SUPPLIER_RATING_LOW" for item in filtered.rejections
    )


def test_rejections_include_actionable_details(dossier) -> None:
    for rejection in dossier.rejections:
        assert rejection.details
        assert rejection.sku.startswith("SRC-")


def test_merchandiser_emits_structured_event(settings: Settings, pair) -> None:
    events = EventLog()
    agent = MerchandiserAgent(settings, AdapterRegistry(settings), events)
    agent.build_dossier(pair)
    completed = events.find("MERCHANDISING_COMPLETED")
    assert completed
    assert completed[0]["data"]["opportunities"] == 6


def test_dossier_does_not_include_hallucinated_urls(dossier) -> None:
    for opportunity in dossier.opportunities:
        assert opportunity.source_listing.url.endswith(".invalid/item/" + opportunity.identifiers.sku)
        assert opportunity.destination_benchmark.reference_url.endswith(
            ".invalid/ip/" + opportunity.identifiers.sku
        )
