from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from merchant_agent.cli import app

runner = CliRunner()


def _env(tmp_path: Path) -> dict[str, str]:
    return {"MERCHANT_AGENT_DATA_DIR": str(tmp_path / "data")}


def test_run_command_creates_artifacts(tmp_path: Path) -> None:
    output = tmp_path / "run"
    result = runner.invoke(
        app,
        [
            "run",
            "--seed",
            "5",
            "--orders",
            "2",
            "--output",
            str(output),
            "--state-dir",
            str(tmp_path / "state"),
        ],
        env=_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    assert (output / "run.json").exists()
    assert "merchant-agent" in result.output
    assert "Orders fulfilled" in result.output


def test_run_command_json_is_machine_readable(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "run",
            "--seed",
            "5",
            "--orders",
            "1",
            "--output",
            str(tmp_path / "run"),
            "--state-dir",
            str(tmp_path / "state"),
            "--json",
        ],
        env=_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["mode"] == "simulation"
    assert payload["metrics"]["orders_fulfilled"] == 1
    assert payload["dossier"]["destination_slug"] == "onbuy"


def test_run_command_scenario_and_region_options(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "run",
            "--seed",
            "5",
            "--orders",
            "1",
            "--scenario",
            "price_spike",
            "--region",
            "GB",
            "--output",
            str(tmp_path / "run"),
            "--state-dir",
            str(tmp_path / "state"),
            "--json",
        ],
        env=_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["scenario"] == "price_spike"
    assert payload["metrics"]["exceptions"] == 1


def test_scout_command_json(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["scout", "--region", "GB", "--json"], env=_env(tmp_path)
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["market_pairs"]
    assert payload["market_pairs"][0]["destination_slug"] == "onbuy"


def test_scout_command_human_output(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scout", "--region", "DE"], env=_env(tmp_path))
    assert result.exit_code == 0, result.output
    assert "Ranked marketplaces" in result.output
    assert ".invalid" in result.output


def test_merchandise_command_json(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "merchandise",
            "--pair",
            "ebay>onbuy",
            "--json",
        ],
        env=_env(tmp_path),
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["source_slug"] == "ebay"
    assert len(payload["opportunities"]) == 6


def test_merchandise_command_rejects_unknown_pair(tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["merchandise", "--pair", "ebay>nowhere"], env=_env(tmp_path)
    )
    assert result.exit_code == 1
    assert "not found" in result.output


def test_live_mode_fails_with_clear_message(tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        ["run", "--mode", "live", "--output", str(tmp_path / "run")],
        env=_env(tmp_path),
    )
    assert result.exit_code == 1
    assert "Live mode" in result.output or "simulation-only" in result.output


def test_config_command(tmp_path: Path) -> None:
    result = runner.invoke(app, ["config"], env=_env(tmp_path))
    assert result.exit_code == 0, result.output
    assert "min_roi_percentage" in result.output
    assert "approval_policy" in result.output


def test_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output
