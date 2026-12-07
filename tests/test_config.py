from __future__ import annotations

from merchant_agent.config import Settings


def test_openrouter_and_api_token_env_aliases(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("MERCHANT_AGENT_API_TOKEN", "api-token")
    settings = Settings()
    assert settings.openrouter_api_key is not None
    assert settings.openrouter_api_key.get_secret_value() == "or-key"
    assert settings.api_token is not None
    assert settings.api_token.get_secret_value() == "api-token"


def test_prefixed_openrouter_key_is_accepted(monkeypatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("MERCHANT_AGENT_OPENROUTER_API_KEY", "prefixed")
    settings = Settings()
    assert settings.openrouter_api_key.get_secret_value() == "prefixed"


def test_list_settings_parse_json_env(monkeypatch) -> None:
    monkeypatch.setenv("MERCHANT_AGENT_SCHEDULER_REGIONS", '["GB", "DE"]')
    monkeypatch.setenv("MERCHANT_AGENT_API_CORS_ORIGINS", '["https://example.com"]')
    settings = Settings()
    assert settings.scheduler_regions == ["GB", "DE"]
    assert settings.api_cors_origins == ["https://example.com"]


def test_scheduler_defaults_are_safe() -> None:
    settings = Settings()
    assert settings.scheduler_enabled is False
    assert settings.copywriter_backend == "template"
    assert settings.api_port == 8080


def test_ci_tokens_are_not_env_assignments() -> None:
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / ".env.example").read_text(encoding="utf-8")
    for key in ("DOCKERHUB_USERNAME", "DOCKERHUB_TOKEN", "GITHUB_TOKEN"):
        assert not re.search(rf"^{key}=", text, flags=re.MULTILINE)
    # Helm values must not be referenced as if they were .env settings.
    assert "openrouter.enabled" not in text


def test_live_marketplace_credentials_accept_conventional_env_names(monkeypatch) -> None:
    monkeypatch.setenv("EBAY_CLIENT_ID", "id")
    monkeypatch.setenv("EBAY_CLIENT_SECRET", "secret")
    monkeypatch.setenv("EBAY_REFRESH_TOKEN", "refresh")
    settings = Settings()
    assert settings.live_credentials_for("ebay") == {
        "client_id": "id",
        "client_secret": "secret",
        "refresh_token": "refresh",
    }
    assert settings.live_credentials_for("amazon") == {}
