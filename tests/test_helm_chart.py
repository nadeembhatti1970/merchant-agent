from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "helm" / "merchant-agent"
HELM = shutil.which("helm")

pytestmark = pytest.mark.skipif(HELM is None, reason="helm is not installed")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [HELM, *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


def test_chart_lints() -> None:
    result = _run("lint", str(CHART))
    assert result.returncode == 0, result.stdout + result.stderr


def test_default_render_includes_24_7_worker_resources() -> None:
    result = _run("template", "test", str(CHART))
    assert result.returncode == 0, result.stderr
    rendered = result.stdout
    assert "kind: Deployment" in rendered
    assert "replicas: 1" in rendered
    assert "kind: PersistentVolumeClaim" in rendered
    assert "storage: 20Gi" in rendered
    assert 'storageClassName: "local-path"' in rendered
    assert 'MERCHANT_AGENT_SCHEDULER_ENABLED: "true"' in rendered
    assert 'MERCHANT_AGENT_HOME_JURISDICTION: "GB"' in rendered
    assert 'MERCHANT_AGENT_LEGAL_REVIEW_REQUIRED: "true"' in rendered
    assert 'MERCHANT_AGENT_LIVE_ADAPTERS: "[]"' in rendered
    assert 'MERCHANT_AGENT_COPYWRITER_BACKEND: "template"' in rendered
    assert "readinessProbe:" in rendered
    assert "kind: Service" in rendered


def test_openrouter_requires_a_secret() -> None:
    result = _run("template", "test", str(CHART), "--set", "config.copywriterBackend=openrouter")
    assert result.returncode != 0
    assert "requires secrets.existingSecret" in result.stderr


def test_openrouter_and_ingress_render() -> None:
    result = _run(
        "template",
        "test",
        str(CHART),
        "--set",
        "config.copywriterBackend=openrouter",
        "--set",
        "secrets.existingSecret=merchant-agent-secrets",
        "--set",
        "ingress.enabled=true",
    )
    assert result.returncode == 0, result.stderr
    rendered = result.stdout
    assert 'MERCHANT_AGENT_COPYWRITER_BACKEND: "openrouter"' in rendered
    assert "kind: Ingress" in rendered
    assert "kind: Secret" not in rendered  # secrets are never templated into the release


def test_openrouter_dedicated_secret_wiring() -> None:
    result = _run(
        "template",
        "test",
        str(CHART),
        "--set",
        "config.copywriterBackend=openrouter",
        "--set",
        "openrouter.existingSecret=merchant-agent-openrouter",
        "--set",
        "openrouter.apiKeySecretKey=OPENROUTER_API_KEY",
    )
    assert result.returncode == 0, result.stderr
    rendered = result.stdout
    assert "name: MERCHANT_AGENT_OPENROUTER_API_KEY" in rendered
    assert "name: merchant-agent-openrouter" in rendered
    assert "key: OPENROUTER_API_KEY" in rendered
    assert 'MERCHANT_AGENT_COPYWRITER_BACKEND: "openrouter"' in rendered


def test_copywriter_backend_must_be_supported() -> None:
    result = _run(
        "template",
        "test",
        str(CHART),
        "--set",
        "config.copywriterBackend=not-a-backend",
    )
    assert result.returncode != 0
    assert "config.copywriterBackend must be 'template' or 'openrouter'" in result.stderr


def test_live_mode_requires_adapter_profiles_and_secret() -> None:
    result = _run("template", "test", str(CHART), "--set", "config.mode=live")
    assert result.returncode != 0
    assert "config.mode=live requires" in result.stderr


def test_live_mode_renders_with_required_settings() -> None:
    result = _run(
        "template",
        "test",
        str(CHART),
        "--set",
        "config.mode=live",
        "--set-json",
        'config.liveAdapters=["ebay"]',
        "--set",
        "config.marketProfilesFile=/etc/merchant-agent/market_profiles.json",
        "--set",
        "secrets.existingSecret=merchant-agent-secrets",
    )
    assert result.returncode == 0, result.stderr
    assert 'MERCHANT_AGENT_MODE: "live"' in result.stdout
    assert r'MERCHANT_AGENT_LIVE_ADAPTERS: "[\"ebay\"]"' in result.stdout
    assert "MERCHANT_AGENT_MARKET_PROFILES_FILE" in result.stdout


def test_replica_count_is_guarded() -> None:
    result = _run("template", "test", str(CHART), "--set", "replicaCount=2")
    assert result.returncode != 0
    assert "replicaCount must be 1" in result.stderr
