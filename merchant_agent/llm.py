"""Optional OpenRouter-backed listing copy.

OpenRouter exposes an OpenAI-compatible chat-completions API. The copywriter
requests strict JSON, validates the response, and appends an independent-resale
disclosure when the model omits it. All transport/parse failures raise
:class:`CopywriterError` so the vendor can fall back to the deterministic
template copywriter and keep the pipeline running.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from .config import Settings
from .copywriting import Copywriter, ListingCopy, TemplateCopywriter
from .errors import MerchantAgentError
from .marketdata import MarketProfile
from .schemas import Opportunity

SYSTEM_PROMPT = """\
You write product listings for an independent resale business.

Rules:
- Return ONLY a JSON object: {"title": "...", "description": "..."}.
- The title must be factual, under 140 characters, and contain no superlatives,
  unverifiable claims, or trademarked marketing slogans.
- The description must be original prose. Never copy marketplace or brand
  marketing copy.
- Do not claim to be an authorized dealer, official seller, or affiliated with
  the brand.
- Mention condition, what is included, handling time, and plain packaging.
- End with a disclosure that this is an independent resale listing that is not
  affiliated with or endorsed by the brand owner.
- Do not invent specifications, accessories, warranties, or certifications.
"""


class CopywriterError(MerchantAgentError):
    """OpenRouter copy generation failed; callers should fall back."""


class OpenRouterCopywriter:
    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        if settings.openrouter_api_key is None:
            raise CopywriterError(
                "copywriter_backend=openrouter requires MERCHANT_AGENT_OPENROUTER_API_KEY"
            )
        self.settings = settings
        self._api_key = settings.openrouter_api_key.get_secret_value()
        self._client = http_client or httpx.Client(
            timeout=httpx.Timeout(settings.openrouter_timeout_seconds)
        )

    # -- public API ---------------------------------------------------------
    def listing_copy(
        self,
        opportunity: Opportunity,
        destination: MarketProfile,
        handling_time_days: int,
        quantity: int,
    ) -> ListingCopy:
        try:
            content = self._complete(
                self._prompt(opportunity, destination, handling_time_days, quantity)
            )
        except CopywriterError:
            raise
        except Exception as exc:  # transport, JSON, or provider errors
            raise CopywriterError(f"OpenRouter copy request failed: {exc}") from exc
        try:
            return self._parse(content, destination)
        except Exception as exc:
            raise CopywriterError(f"OpenRouter returned unusable copy: {exc}") from exc

    # -- internals ----------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Title": self.settings.openrouter_app_name,
        }
        if self.settings.openrouter_site_url:
            headers["HTTP-Referer"] = self.settings.openrouter_site_url
        return headers

    def _complete(self, prompt: str) -> str:
        payload: dict[str, Any] = {
            "model": self.settings.openrouter_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": self.settings.openrouter_temperature,
            "max_tokens": self.settings.openrouter_max_tokens,
        }
        response = self._client.post(
            f"{self.settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers=self._headers(),
            json=payload,
        )
        response.raise_for_status()
        body = response.json()
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise CopywriterError("OpenRouter response did not contain a message") from exc
        if not isinstance(content, str) or not content.strip():
            raise CopywriterError("OpenRouter returned empty content")
        return content

    @staticmethod
    def _prompt(
        opportunity: Opportunity,
        destination: MarketProfile,
        handling_time_days: int,
        quantity: int,
    ) -> str:
        notes = "\n".join(f"- {note}" for note in opportunity.compliance_notes) or "- none"
        return (
            f"Marketplace: {destination.platform_name}\n"
            f"Product: {opportunity.product_title}\n"
            f"Brand: {opportunity.brand}\n"
            f"Category: {opportunity.category}\n"
            f"Condition: {opportunity.condition}\n"
            f"UPC: {opportunity.identifiers.upc}\n"
            f"MPN: {opportunity.identifiers.mpn}\n"
            f"Supplier: {opportunity.supplier_metrics.seller_name} "
            f"({opportunity.supplier_metrics.rating_percentage:.1f}% rating)\n"
            f"Units available: {quantity}\n"
            f"Handling time: {handling_time_days} business days\n"
            f"Compliance notes:\n{notes}\n"
        )

    @staticmethod
    def _parse(content: str, destination: MarketProfile) -> ListingCopy:
        text = content.strip()
        if text.startswith("```"):
            lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
            text = "\n".join(lines)
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("no JSON object found")
        data = json.loads(text[start : end + 1])
        title = str(data.get("title", "")).strip()
        description = str(data.get("description", "")).strip()
        if not title or not description:
            raise ValueError("title and description are required")
        title = title[: TemplateCopywriter.MAX_TITLE].strip()
        disclosure = (
            f"Disclosure: This is an independent resale listing on "
            f"{destination.platform_name}. It is not affiliated with, sponsored by, "
            "or endorsed by the brand owner."
        )
        if "independent resale" not in description.lower():
            description = f"{description}\n\n{disclosure}"
        return ListingCopy(title=title, description=description)


def build_copywriter(settings: Settings) -> Copywriter:
    """Select the configured copywriter with a safe, explicit default."""
    if settings.copywriter_backend == "openrouter":
        return OpenRouterCopywriter(settings)
    return TemplateCopywriter()
