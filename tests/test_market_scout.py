from __future__ import annotations

from merchant_agent.orchestrator import MerchantPipeline


def test_discovery_report_is_ranked_and_deterministic(pipeline: MerchantPipeline) -> None:
    first = pipeline.discover()
    second = pipeline.discover()
    assert first.mode == "simulation"
    assert len(first.recommended_markets) == 10
    assert [market.rank for market in first.recommended_markets] == list(range(1, 11))
    assert [market.slug for market in first.recommended_markets] == [
        market.slug for market in second.recommended_markets
    ]
    scores = [float(market.score) for market in first.recommended_markets]
    assert scores == sorted(scores, reverse=True)
    assert len(first.market_pairs) == 4
    pair_scores = [float(pair.score) for pair in first.market_pairs]
    assert pair_scores == sorted(pair_scores, reverse=True)


def test_top_pair_is_ebay_to_onbuy(pipeline: MerchantPipeline) -> None:
    report = pipeline.discover()
    top = report.market_pairs[0]
    assert (top.source_slug, top.destination_slug) == ("ebay", "onbuy")
    assert top.source_market == "eBay UK"
    assert "GB" in top.pair_rationale
    assert top.estimated_fee_drag_percentage > 0


def test_all_simulation_urls_use_reserved_invalid_domain(pipeline: MerchantPipeline) -> None:
    report = pipeline.discover()
    assert all(market.url.endswith(".invalid") for market in report.recommended_markets)
    assert all(market.data_source == "simulation" for market in report.recommended_markets)


def test_region_filter_applies_to_markets_and_pairs(pipeline: MerchantPipeline) -> None:
    report = pipeline.discover(regions=["DE"])
    assert report.target_regions == ["DE"]
    assert all("DE" in market.supported_regions for market in report.recommended_markets)
    assert report.market_pairs
    assert all(
        "DE" in pipeline.registry.market(item.source_slug).supported_regions
        and "DE" in pipeline.registry.market(item.destination_slug).supported_regions
        for item in report.market_pairs
    )
    # OnBuy is GB-only, so it cannot appear in a DE-scoped report.
    assert all(market.slug != "onbuy" for market in report.recommended_markets)


def test_region_without_source_market_produces_no_pairs(pipeline: MerchantPipeline) -> None:
    report = pipeline.discover(regions=["JP"])
    assert report.recommended_markets
    assert report.market_pairs == []


def test_pairs_never_use_the_same_marketplace(pipeline: MerchantPipeline) -> None:
    report = pipeline.discover()
    assert all(item.source_slug != item.destination_slug for item in report.market_pairs)
