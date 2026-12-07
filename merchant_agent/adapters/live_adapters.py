"""Concrete live-adapter classes for every simulated marketplace.

These classes provide the marketplace-specific credential names, profile wiring
and a shared HTTP client. They deliberately do **not** guess API paths, payloads
or OAuth flows: each method must be completed against the marketplace's current
official seller/buyer documentation and sandbox. Until then, calls fail closed.

The registry is the single source of truth for
``MERCHANT_AGENT_LIVE_ADAPTERS``; no module-path mapping is required.
"""

from __future__ import annotations

from typing import ClassVar

import httpx

from ..config import Settings
from ..errors import LiveModeUnavailable
from ..marketdata import MarketProfile
from .live import LiveMarketplaceAdapter

DEFAULT_TIMEOUT = 30.0


class HttpLiveAdapter(LiveMarketplaceAdapter):
    """Shared HTTP plumbing for marketplace-specific live adapters."""

    slug: ClassVar[str] = ""
    platform: ClassVar[str] = ""
    credential_names: ClassVar[tuple[str, ...]] = ()
    api_base: ClassVar[str] = ""

    def __init__(
        self,
        profile: MarketProfile,
        *,
        credentials: dict[str, str],
        settings: Settings | None = None,
    ) -> None:
        super().__init__(profile, credentials=credentials, settings=settings)
        self._client = httpx.Client(
            timeout=httpx.Timeout(
                settings.live_http_timeout_seconds if settings else DEFAULT_TIMEOUT
            )
        )

    def auth_headers(self) -> dict[str, str]:
        """Override with the marketplace's current OAuth/API-key scheme."""
        return {}

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        if not self.api_base:
            raise LiveModeUnavailable(
                f"{self.platform or self.slug} adapter: set api_base from current "
                "official documentation before making live calls"
            )
        response = self._client.request(
            method,
            f"{self.api_base.rstrip('/')}/{path.lstrip('/')}",
            headers=self.auth_headers(),
            **kwargs,
        )
        response.raise_for_status()
        return response

    def close(self) -> None:
        self._client.close()


class EbayAdapter(HttpLiveAdapter):
    slug = "ebay"
    platform = "eBay"
    credential_names = ("client_id", "client_secret", "refresh_token")
    # Implement OAuth refresh, Browse/Sell APIs, order polling and listing update.


class AmazonAdapter(HttpLiveAdapter):
    slug = "amazon"
    platform = "Amazon SP-API"
    credential_names = (
        "lwa_client_id",
        "lwa_client_secret",
        "refresh_token",
        "seller_id",
        "aws_access_key_id",
        "aws_secret_access_key",
        "aws_region",
    )
    # Implement LWA, SigV4, SP-API catalog/pricing/orders/reports/feeds.


class AliExpressAdapter(HttpLiveAdapter):
    slug = "aliexpress"
    platform = "AliExpress"
    credential_names = ("app_key", "app_secret", "access_token")
    # Implement top API signing, product search, order polling and dropshipping.


class TemuAdapter(HttpLiveAdapter):
    slug = "temu"
    platform = "Temu"
    credential_names = ("app_key", "app_secret", "access_token")
    # Implement Temu Partner API auth, product/order polling and fulfilment
    # against the current partner.temu.com documentation after approval.


class OnBuyAdapter(HttpLiveAdapter):
    slug = "onbuy"
    platform = "OnBuy"
    credential_names = ("api_key", "api_secret")
    # Implement OnBuy seller API auth, catalogue, listings and orders.


class EtsyAdapter(HttpLiveAdapter):
    slug = "etsy"
    platform = "Etsy"
    credential_names = ("keystring", "shared_secret", "refresh_token", "shop_id")
    # Implement Etsy Open API v3 OAuth scopes, listings and orders.


class StockXAdapter(HttpLiveAdapter):
    slug = "stockx"
    platform = "StockX"
    credential_names = ("api_key", "api_secret")
    # Implement partner API catalogue/authentication/order flows after approval.


class ReverbAdapter(HttpLiveAdapter):
    slug = "reverb"
    platform = "Reverb"
    credential_names = ("access_token",)
    # Implement Reverb API listings and order polling.


class MercadoLibreAdapter(HttpLiveAdapter):
    slug = "mercadolibre"
    platform = "Mercado Libre"
    credential_names = ("client_id", "client_secret", "refresh_token")
    # Implement OAuth, MLA/MLM site search, listings and orders.


class RakutenAdapter(HttpLiveAdapter):
    slug = "rakuten"
    platform = "Rakuten"
    credential_names = ("service_secret", "license_key")
    # Implement RMS API auth, inventory/order endpoints and Japanese tax rules.


class AllegroAdapter(HttpLiveAdapter):
    slug = "allegro"
    platform = "Allegro"
    credential_names = ("client_id", "client_secret", "refresh_token")
    # Implement OAuth, offer management and order polling with required User-Agent.


LIVE_ADAPTER_REGISTRY: dict[str, type[HttpLiveAdapter]] = {
    "ebay": EbayAdapter,
    "amazon": AmazonAdapter,
    "aliexpress": AliExpressAdapter,
    "temu": TemuAdapter,
    "onbuy": OnBuyAdapter,
    "etsy": EtsyAdapter,
    "stockx": StockXAdapter,
    "reverb": ReverbAdapter,
    "mercadolibre": MercadoLibreAdapter,
    "rakuten": RakutenAdapter,
    "allegro": AllegroAdapter,
}
