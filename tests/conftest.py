"""Shared test fixtures. Every test runs fully offline against the simulation."""

from __future__ import annotations

from pathlib import Path

import pytest

from merchant_agent.adapters.registry import AdapterRegistry
from merchant_agent.config import Settings
from merchant_agent.events import EventLog
from merchant_agent.orchestrator import MerchantPipeline
from merchant_agent.state import StateStore


@pytest.fixture(autouse=True)
def _ignore_local_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep developer/CI credentials in a local .env out of the test suite."""
    monkeypatch.setitem(Settings.model_config, "env_file", tmp_path / "absent.env")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        mode="simulation",
        simulation_seed=7,
        state_dir=tmp_path / "state",
        output_dir=tmp_path / "runs",
        data_dir=tmp_path / "data",
    )


@pytest.fixture
def events(tmp_path: Path) -> EventLog:
    return EventLog(tmp_path / "events.jsonl")


@pytest.fixture
def state(settings: Settings) -> StateStore:
    return StateStore(settings.state_dir)


@pytest.fixture
def registry(settings: Settings) -> AdapterRegistry:
    return AdapterRegistry(settings)


@pytest.fixture
def pipeline(settings: Settings, tmp_path: Path) -> MerchantPipeline:
    return MerchantPipeline(
        settings,
        events=EventLog(tmp_path / "pipeline-events.jsonl"),
        state=StateStore(tmp_path / "pipeline-state"),
    )


@pytest.fixture
def pair(pipeline: MerchantPipeline):
    return pipeline.discover().market_pairs[0]


@pytest.fixture
def dossier(pipeline: MerchantPipeline, pair):
    return pipeline.merchandise(pair)


@pytest.fixture
def published(pipeline: MerchantPipeline, dossier):
    return pipeline.publish(dossier)


@pytest.fixture
def customer(pipeline: MerchantPipeline):
    return pipeline.registry.require_world().customers[0]
