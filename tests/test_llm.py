from __future__ import annotations

import json

import httpx
import pytest

from merchant_agent.config import Settings
from merchant_agent.llm import CopywriterError, OpenRouterCopywriter, build_copywriter


def _settings(**overrides) -> Settings:
    data = {
        "copywriter_backend": "openrouter",
        "openrouter_api_key": "test-key",
        "openrouter_model": "test/model",
        "openrouter_app_name": "merchant-agent-tests",
        "openrouter_site_url": "https://example.com",
    }
    data.update(overrides)
    return Settings(**data)


def _opportunity(dossier):
    return dossier.opportunities[0]


def _handler(captured: dict, content: str):
    def handle(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}}]},
        )

    return handle


def test_openrouter_copywriter_parses_json(dossier, pipeline) -> None:
    captured: dict = {}
    transport = httpx.MockTransport(
        _handler(
            captured,
            json.dumps(
                {
                    "title": "Anker 737 Power Bank 24000mAh",
                    "description": "New condition power bank. Plain packaging. "
                    "This is an independent resale listing.",
                }
            ),
        )
    )
    writer = OpenRouterCopywriter(
        _settings(), http_client=httpx.Client(transport=transport)
    )
    destination = pipeline.registry.market("onbuy")
    opportunity = _opportunity(dossier)
    copy = writer.listing_copy(opportunity, destination, 11, 18)

    assert copy.title == "Anker 737 Power Bank 24000mAh"
    assert "Plain packaging" in copy.description
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer test-key"
    assert captured["headers"]["x-title"] == "merchant-agent-tests"
    assert captured["payload"]["model"] == "test/model"
    assert captured["payload"]["messages"][0]["role"] == "system"
    assert opportunity.product_title in captured["payload"]["messages"][1]["content"]


def test_openrouter_appends_disclosure_when_missing(dossier, pipeline) -> None:
    transport = httpx.MockTransport(
        _handler(
            {},
            '```json\n{"title": "Test title", "description": "A factual description."}\n```',
        )
    )
    writer = OpenRouterCopywriter(
        _settings(), http_client=httpx.Client(transport=transport)
    )
    copy = writer.listing_copy(
        _opportunity(dossier), pipeline.registry.market("onbuy"), 8, 5
    )
    assert "independent resale listing on OnBuy" in copy.description


def test_openrouter_http_error_raises_copywriter_error(dossier, pipeline) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limited"})

    writer = OpenRouterCopywriter(
        _settings(), http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(CopywriterError):
        writer.listing_copy(
            _opportunity(dossier), pipeline.registry.market("onbuy"), 8, 5
        )


def test_openrouter_invalid_json_raises_copywriter_error(dossier, pipeline) -> None:
    writer = OpenRouterCopywriter(
        _settings(),
        http_client=httpx.Client(
            transport=httpx.MockTransport(_handler({}, "not json at all"))
        ),
    )
    with pytest.raises(CopywriterError):
        writer.listing_copy(
            _opportunity(dossier), pipeline.registry.market("onbuy"), 8, 5
        )


def test_missing_key_fails_explicitly() -> None:
    with pytest.raises(CopywriterError):
        OpenRouterCopywriter(_settings(openrouter_api_key=None))


def test_build_copywriter_selects_backend(dossier) -> None:
    from merchant_agent.copywriting import TemplateCopywriter

    assert isinstance(build_copywriter(Settings()), TemplateCopywriter)
    assert isinstance(build_copywriter(_settings()), OpenRouterCopywriter)
    with pytest.raises(CopywriterError):
        build_copywriter(_settings(openrouter_api_key=None))
