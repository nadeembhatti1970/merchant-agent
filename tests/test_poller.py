from __future__ import annotations

import asyncio
import json
from pathlib import Path

from merchant_agent.adapters.simulation import SimulationWorld
from merchant_agent.config import Settings
from merchant_agent.orchestrator import MerchantPipeline
from merchant_agent.poller import OrderPoller


def _settings(tmp_path: Path) -> Settings:
    world = SimulationWorld.load()
    profiles = []
    for slug, url in (("ebay", "https://www.ebay.co.uk"), ("onbuy", "https://www.onbuy.com")):
        profiles.append(
            world.market(slug).model_copy(
                update={"data_source": "live", "url": url}
            ).model_dump(mode="json")
        )
    profile_file = tmp_path / "market_profiles.json"
    profile_file.write_text(json.dumps({"markets": profiles}), encoding="utf-8")
    return Settings(
        mode="live",
        state_dir=tmp_path / "state",
        data_dir=tmp_path / "data",
        output_dir=tmp_path / "runs",
        live_adapters=["ebay", "onbuy"],
        market_profiles_file=profile_file,
        ebay_client_id="id",
        ebay_client_secret="secret",
        ebay_refresh_token="refresh",
        onbuy_api_key="onbuy-id",
        onbuy_api_secret="onbuy-secret",
        poller_initial_delay_seconds=0,
    )


def test_poller_reports_unimplemented_adapter(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    pipeline = MerchantPipeline(settings)
    poller = OrderPoller(
        pipeline, settings, pipeline.events, asyncio.Lock()
    )
    summary = asyncio.run(poller.poll_once())
    assert summary["marketplaces"] == 1
    assert summary["adapter_not_implemented"] == 1
    assert summary["errors"]
    assert pipeline.events.find("POLLER_ADAPTER_NOT_IMPLEMENTED")
    assert pipeline.events.find("POLLER_CYCLE")
