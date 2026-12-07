from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "create-k8s-secret.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None, reason="bash is not installed"
)


def _fake_kubectl(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    kubectl = bin_dir / "kubectl"
    kubectl.write_text(
        """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$KUBECTL_LOG"
for arg in "$@"; do
  if [[ "$arg" == --from-env-file=* ]]; then
    cp "${arg#*=}" "$SECRET_CAPTURE"
  fi
done
cat >/dev/null 2>&1 || true
exit 0
""",
        encoding="utf-8",
    )
    kubectl.chmod(0o755)
    return bin_dir


def _run_script(
    tmp_path: Path, env_file: Path, *extra: str
) -> subprocess.CompletedProcess[str]:
    log = tmp_path / "kubectl.log"
    capture = tmp_path / "secret.env"
    log.touch()
    environment = {
        **os.environ,
        "PATH": f"{_fake_kubectl(tmp_path)}:{os.environ['PATH']}",
        "KUBECTL_LOG": str(log),
        "SECRET_CAPTURE": str(capture),
    }
    return subprocess.run(
        ["bash", str(SCRIPT), "--env-file", str(env_file), *extra],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )


def test_script_copies_only_credentials(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "MERCHANT_AGENT_CURRENCY=GBP",
                "MERCHANT_AGENT_API_TOKEN=api-secret",
                "OPENROUTER_API_KEY=sk-or-secret",
                "MERCHANT_AGENT_OPENROUTER_API_KEY=${OPENROUTER_API_KEY}",
                "DOCKERHUB_USERNAME=do-not-copy",
                "DOCKERHUB_TOKEN=do-not-copy",
                "GITHUB_TOKEN=do-not-copy",
                "EBAY_CLIENT_ID=ebay-client",
                "EBAY_CLIENT_SECRET=ebay-secret",
                "",
            ]
        ),
        encoding="utf-8",
    )
    result = _run_script(tmp_path, env_file)
    assert result.returncode == 0, result.stdout + result.stderr
    secret = (tmp_path / "secret.env").read_text(encoding="utf-8")
    assert "MERCHANT_AGENT_API_TOKEN=api-secret" in secret
    assert "OPENROUTER_API_KEY=sk-or-secret" in secret
    assert "MERCHANT_AGENT_OPENROUTER_API_KEY=sk-or-secret" in secret
    assert "DOCKERHUB_USERNAME" not in secret
    assert "DOCKERHUB_TOKEN" not in secret
    assert "GITHUB_TOKEN" not in secret
    assert "EBAY_CLIENT_ID=ebay-client" in secret
    assert "EBAY_CLIENT_SECRET=ebay-secret" in secret
    assert "MERCHANT_AGENT_CURRENCY" not in secret
    assert "Applied secret merchant-agent/merchant-agent-secrets." in result.stdout
    log = (tmp_path / "kubectl.log").read_text(encoding="utf-8")
    assert "create secret generic merchant-agent-secrets" in log


def test_script_supports_namespace_and_context(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("MERCHANT_AGENT_API_TOKEN=token\n", encoding="utf-8")
    result = _run_script(
        tmp_path,
        env_file,
        "--namespace",
        "custom-ns",
        "--secret-name",
        "custom-secret",
        "--context",
        "kind-test",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    log = (tmp_path / "kubectl.log").read_text(encoding="utf-8")
    assert "--context kind-test" in log
    assert "custom-ns" in log
    assert "custom-secret" in log


def test_script_fails_without_supported_credentials(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("MERCHANT_AGENT_CURRENCY=GBP\n", encoding="utf-8")
    result = _run_script(tmp_path, env_file)
    assert result.returncode == 1
    assert "No supported credentials" in result.stderr


def test_script_fails_for_missing_env_file(tmp_path: Path) -> None:
    result = _run_script(tmp_path, tmp_path / "missing.env")
    assert result.returncode == 1
    assert "Environment file not found" in result.stderr


def test_script_rejects_quoted_values(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text('MERCHANT_AGENT_API_TOKEN="quoted"\n', encoding="utf-8")
    result = _run_script(tmp_path, env_file)
    assert result.returncode == 1
    assert "must use an unquoted" in result.stderr
