from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from merchant_agent.config import Settings
from merchant_agent.errors import LiveModeUnavailable, MerchantAgentError
from merchant_agent.events import EventLog
from merchant_agent.jsonio import read_json
from merchant_agent.orchestrator import MerchantPipeline
from merchant_agent.state import StateStore


def test_full_run_writes_all_artifacts(pipeline: MerchantPipeline, tmp_path: Path) -> None:
    output = tmp_path / "run"
    report = pipeline.run(order_count=3, scenario="happy", output_dir=output)
    assert output.exists()
    for name in (
        "run.json",
        "discovery.json",
        "dossier.json",
        "listings.json",
        "orders.json",
        "receipts.json",
        "sync_events.json",
        "approvals.json",
        "events.json",
        "summary.md",
    ):
        assert (output / name).exists(), name

    assert report.metrics.markets_evaluated == 11
    assert report.metrics.pairs_proposed == 5
    assert report.metrics.opportunities_found == 6
    assert report.metrics.opportunities_rejected == 5
    assert report.metrics.listings_published == 6
    assert report.metrics.listings_blocked == 0
    assert report.metrics.orders_received == 3
    assert report.metrics.orders_fulfilled == 3
    assert report.metrics.exceptions == 0
    assert report.metrics.net_profit > 0
    assert report.metrics.average_roi >= Decimal("25")

    run_json = read_json(output / "run.json")
    assert run_json["run_id"] == report.run_id
    assert run_json["metrics"]["orders_fulfilled"] == 3
    assert "Simulation run" in (output / "summary.md").read_text(encoding="utf-8")
    assert "fictional" in (output / "summary.md").read_text(encoding="utf-8")


def test_artifacts_redact_customer_pii(pipeline: MerchantPipeline, tmp_path: Path) -> None:
    output = tmp_path / "privacy"
    report = pipeline.run(order_count=2, scenario="happy", output_dir=output)
    assert report.orders[0].shipping_address.full_name  # in-memory handoff intact
    for name in ("run.json", "orders.json", "events.json"):
        text = (output / name).read_text(encoding="utf-8")
        assert "Alex Morgan" not in text
        assert "100 Simulation Way" not in text
        assert "+1-555-0101" not in text
    orders = read_json(output / "orders.json")
    assert orders[0]["shipping_address"]["full_name"] == "[REDACTED]"
    assert orders[0]["shipping_address"]["city"]


def test_price_spike_scenario_halts_first_order(
    pipeline: MerchantPipeline, tmp_path: Path
) -> None:
    report = pipeline.run(order_count=2, scenario="price_spike", output_dir=tmp_path / "spike")
    halted = [r for r in report.receipts if r.fulfillment_status == "EXCEPTION_HALTED"]
    assert len(halted) == 1
    assert halted[0].exception_reason == "PRICE_SPIKE"
    assert report.metrics.exceptions == 1
    assert report.metrics.orders_fulfilled == 1
    assert any(
        event["event"] == "SCENARIO_APPLIED" for event in pipeline.events.records
    )


def test_stockout_scenario_halts_first_order(
    pipeline: MerchantPipeline, tmp_path: Path
) -> None:
    report = pipeline.run(order_count=2, scenario="stockout", output_dir=tmp_path / "stock")
    halted = [r for r in report.receipts if r.fulfillment_status == "EXCEPTION_HALTED"]
    assert len(halted) == 1
    assert halted[0].exception_reason == "OUT_OF_STOCK"
    assert report.metrics.exceptions == 1


def test_deny_policy_run_blocks_reviewed_listings(
    settings: Settings, tmp_path: Path
) -> None:
    denied = settings.model_copy(update={"approval_policy": "deny"})
    pipeline = MerchantPipeline(
        denied,
        events=EventLog(tmp_path / "deny-events.jsonl"),
        state=StateStore(tmp_path / "deny-state"),
    )
    report = pipeline.run(order_count=1, scenario="happy", output_dir=tmp_path / "deny")
    assert report.metrics.listings_published == 3
    assert report.metrics.listings_blocked == 3
    assert report.metrics.approvals_denied >= 3
    assert all(item.internal_sku != "SRC-1002" for item in report.listings)


def test_runs_are_deterministic_for_a_fixed_seed(
    settings: Settings, tmp_path: Path
) -> None:
    def execute(name: str):
        pipeline = MerchantPipeline(
            settings,
            events=EventLog(tmp_path / f"{name}-events.jsonl"),
            state=StateStore(tmp_path / f"{name}-state"),
        )
        return pipeline.run(
            order_count=2, scenario="happy", output_dir=tmp_path / name
        )

    first = execute("first")
    second = execute("second")
    assert first.metrics.model_dump() == second.metrics.model_dump()
    assert [
        (order.destination_listing_id, order.source_sku) for order in first.orders
    ] == [
        (order.destination_listing_id, order.source_sku) for order in second.orders
    ]
    assert [receipt.fulfillment_status for receipt in first.receipts] == [
        receipt.fulfillment_status for receipt in second.receipts
    ]
    assert first.dossier.model_dump(exclude={"generated_at"}) == second.dossier.model_dump(
        exclude={"generated_at"}
    )


def test_repeated_runs_are_isolated(
    pipeline: MerchantPipeline, tmp_path: Path
) -> None:
    first = pipeline.run(order_count=1, scenario="happy", output_dir=tmp_path / "first")
    second = pipeline.run(order_count=1, scenario="happy", output_dir=tmp_path / "second")
    assert first.orders[0].destination_order_id != second.orders[0].destination_order_id
    assert second.receipts[0].idempotent_replay is False
    assert second.metrics.orders_fulfilled == 1
    assert second.metrics.approvals_requested == 3


def test_region_without_pairs_raises(pipeline: MerchantPipeline, tmp_path: Path) -> None:
    with pytest.raises(MerchantAgentError):
        pipeline.run(regions=["JP"], output_dir=tmp_path / "jp")


def test_unknown_scenario_rejected(pipeline: MerchantPipeline, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        pipeline.run(scenario="moon_phase", output_dir=tmp_path / "bad")


def test_live_mode_requires_real_adapters(tmp_path: Path) -> None:
    settings = Settings(
        mode="live",
        state_dir=tmp_path / "state",
        output_dir=tmp_path / "runs",
        data_dir=tmp_path / "data",
    )
    with pytest.raises(LiveModeUnavailable):
        MerchantPipeline(settings)
