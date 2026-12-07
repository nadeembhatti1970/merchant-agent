from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from merchant_agent.adapters.live import LiveMarketplaceAdapter, load_live_profiles
from merchant_agent.adapters.registry import AdapterRegistry
from merchant_agent.adapters.simulation import SimulationWorld
from merchant_agent.api import create_app
from merchant_agent.config import Settings
from merchant_agent.errors import LiveModeUnavailable
from merchant_agent.orchestrator import MerchantPipeline


def _profile_file(tmp_path: Path) -> Path:
    world = SimulationWorld.load()
    profile = world.market("ebay").model_copy(
        update={"data_source": "live", "url": "https://live.example.invalid"}
    )
    path = tmp_path / "market_profiles.json"
    onbuy = world.market("onbuy").model_copy(
        update={"data_source": "live", "url": "https://www.onbuy.com"}
    )
    path.write_text(
        json.dumps(
            {
                "markets": [
                    profile.model_dump(mode="json"),
                    onbuy.model_dump(mode="json"),
                ],
                "notice": "replace with verified live market data",
            }
        ),
        encoding="utf-8",
    )
    return path


def _live_settings(tmp_path: Path, **overrides) -> Settings:
    data = {
        "mode": "live",
        "state_dir": tmp_path / "state",
        "data_dir": tmp_path / "data",
        "output_dir": tmp_path / "runs",
        "live_adapters": ["ebay"],
        "market_profiles_file": _profile_file(tmp_path),
        "ebay_client_id": "client-id",
        "ebay_client_secret": "client-secret",
        "ebay_refresh_token": "refresh-token",
        "scheduler_enabled": False,
    }
    data.update(overrides)
    return Settings(**data)


def test_live_registry_loads_configured_adapter(tmp_path: Path) -> None:
    settings = _live_settings(tmp_path)
    registry = AdapterRegistry(settings)
    adapter = registry.get("ebay")
    assert isinstance(adapter, LiveMarketplaceAdapter)
    assert adapter.__class__.__name__ == "EbayAdapter"
    assert adapter.data_source == "live"
    assert adapter.credential("client_id") == "client-id"
    assert adapter.credential("client_secret") == "client-secret"
    with pytest.raises(NotImplementedError):
        adapter.offers()


def test_live_registry_requires_adapters_profiles_and_credentials(tmp_path: Path) -> None:
    profile = _profile_file(tmp_path)
    with pytest.raises(LiveModeUnavailable):
        AdapterRegistry(
            Settings(
                mode="live",
                state_dir=tmp_path / "state",
                data_dir=tmp_path / "data",
                output_dir=tmp_path / "runs",
                market_profiles_file=profile,
            )
        )

    with pytest.raises(LiveModeUnavailable):
        AdapterRegistry(
            Settings(
                mode="live",
                state_dir=tmp_path / "state",
                data_dir=tmp_path / "data",
                output_dir=tmp_path / "runs",
                live_adapters=["ebay"],
                market_profiles_file=profile,
            )
        )

    with pytest.raises(LiveModeUnavailable):
        AdapterRegistry(
            Settings(
                mode="live",
                state_dir=tmp_path / "state",
                data_dir=tmp_path / "data",
                output_dir=tmp_path / "runs",
                live_adapters=["not-implemented"],
                market_profiles_file=profile,
                ebay_client_id="id",
                ebay_client_secret="secret",
                ebay_refresh_token="refresh",
            )
        )


def test_live_pipeline_blocks_simulation_run(tmp_path: Path) -> None:
    pipeline = MerchantPipeline(_live_settings(tmp_path))
    with pytest.raises(LiveModeUnavailable):
        pipeline.run(order_count=1)


def test_live_api_skips_scheduler_and_rejects_simulation_run(tmp_path: Path) -> None:
    settings = _live_settings(
        tmp_path,
        scheduler_enabled=True,
        scheduler_initial_delay_seconds=0,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        dashboard = client.get("/api/v1/dashboard").json()
        assert dashboard["mode"] == "live"
        assert dashboard["marketplaces"][0]["data_source"] == "live"
        assert dashboard["latest_run"] is None
        health = client.get("/api/v1/status").json()
        assert health["mode"] == "live"
        assert health["live_adapters"] == ["ebay"]
        assert health["scheduler"]["running"] is False
        assert "live mode" in health["scheduler"]["note"]
        assert health["poller"]["enabled"] is True
        assert health["poller"]["running"] is True
        response = client.post(
            "/api/v1/pipeline/run", json={"order_count": 1, "scenario": "happy"}
        )
        assert response.status_code == 409
        assert "simulation-only" in response.json()["detail"]


def test_repository_profile_template_has_all_required_attributes() -> None:
    settings = Settings(
        market_profiles_file=Path(__file__).resolve().parents[1]
        / "config"
        / "market_profiles.json"
    )
    profiles = load_live_profiles(settings)
    assert set(profiles) == {
        "ebay",
        "aliexpress",
        "temu",
        "amazon",
        "onbuy",
        "etsy",
        "stockx",
        "reverb",
        "mercadolibre",
        "rakuten",
        "allegro",
    }
    for profile in profiles.values():
        assert profile.data_source == "live"
        assert profile.fees.commission_rate >= 0
        assert profile.supported_regions
        assert profile.currencies
        assert profile.dropshipping_policy_notes


def test_all_marketplace_slugs_have_builtin_adapter_classes() -> None:
    from merchant_agent.adapters.live_adapters import LIVE_ADAPTER_REGISTRY

    assert set(LIVE_ADAPTER_REGISTRY) == {
        "ebay",
        "amazon",
        "aliexpress",
        "temu",
        "onbuy",
        "etsy",
        "stockx",
        "reverb",
        "mercadolibre",
        "rakuten",
        "allegro",
    }
    assert all(
        issubclass(adapter_class, LiveMarketplaceAdapter)
        for adapter_class in LIVE_ADAPTER_REGISTRY.values()
    )
