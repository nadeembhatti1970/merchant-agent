"""Runtime configuration.

Environment variables use the ``MERCHANT_AGENT_`` prefix, e.g.::

    MERCHANT_AGENT_MIN_ROI_PERCENTAGE=30
    MERCHANT_AGENT_AUTO_PURCHASE_LIMIT=150
    MERCHANT_AGENT_APPROVAL_POLICY=queue
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from .schemas import Thresholds


def _secret_field(env_name: str):
    return Field(
        default=None,
        validation_alias=AliasChoices(f"MERCHANT_AGENT_{env_name}", env_name),
    )


def _text_field(env_name: str):
    return Field(
        default=None,
        validation_alias=AliasChoices(f"MERCHANT_AGENT_{env_name}", env_name),
    )


_LIVE_CREDENTIAL_FIELDS: dict[str, dict[str, str]] = {
    "ebay": {
        "client_id": "ebay_client_id",
        "client_secret": "ebay_client_secret",
        "refresh_token": "ebay_refresh_token",
    },
    "amazon": {
        "lwa_client_id": "amazon_lwa_client_id",
        "lwa_client_secret": "amazon_lwa_client_secret",
        "refresh_token": "amazon_refresh_token",
        "seller_id": "amazon_seller_id",
        "aws_access_key_id": "amazon_aws_access_key_id",
        "aws_secret_access_key": "amazon_aws_secret_access_key",
        "aws_region": "amazon_aws_region",
    },
    "aliexpress": {
        "app_key": "aliexpress_app_key",
        "app_secret": "aliexpress_app_secret",
        "access_token": "aliexpress_access_token",
    },
    "temu": {
        "app_key": "temu_app_key",
        "app_secret": "temu_app_secret",
        "access_token": "temu_access_token",
    },
    "onbuy": {"api_key": "onbuy_api_key", "api_secret": "onbuy_api_secret"},
    "etsy": {
        "keystring": "etsy_keystring",
        "shared_secret": "etsy_shared_secret",
        "refresh_token": "etsy_refresh_token",
        "shop_id": "etsy_shop_id",
    },
    "stockx": {"api_key": "stockx_api_key", "api_secret": "stockx_api_secret"},
    "reverb": {"access_token": "reverb_access_token"},
    "mercadolibre": {
        "client_id": "mercadolibre_client_id",
        "client_secret": "mercadolibre_client_secret",
        "refresh_token": "mercadolibre_refresh_token",
    },
    "rakuten": {
        "service_secret": "rakuten_service_secret",
        "license_key": "rakuten_license_key",
    },
    "allegro": {
        "client_id": "allegro_client_id",
        "client_secret": "allegro_client_secret",
        "refresh_token": "allegro_refresh_token",
    },
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MERCHANT_AGENT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    mode: Literal["simulation", "live"] = "simulation"
    # The business is UK-centred; reporting and fixture prices are GBP.
    currency: str = "GBP"
    home_jurisdiction: str = "GB"

    # --- Merchandising thresholds -----------------------------------------
    min_roi_percentage: Decimal = Field(default=Decimal("25"), ge=0)
    min_net_profit: Decimal = Field(default=Decimal("5"), ge=0)
    min_seller_rating: float = Field(default=95.0, ge=0, le=100)
    min_stock_depth: int = Field(default=5, ge=0)
    max_source_delivery_days: int = Field(default=21, ge=1)
    budget_per_order: Decimal = Field(default=Decimal("400"), gt=0)
    max_price_premium: Decimal = Field(default=Decimal("0.15"), ge=0)
    return_buffer_rate: Decimal = Field(default=Decimal("0.03"), ge=0, le=1)
    max_source_price_increase: Decimal = Field(default=Decimal("0.05"), ge=0, le=1)

    # --- Purchase controls -------------------------------------------------
    purchases_enabled: bool = True
    # Initial capital is tightly capped until revenue starts funding purchases.
    initial_investment_daily_limit: Decimal = Field(default=Decimal("7"), ge=0)
    initial_investment_monthly_limit: Decimal = Field(default=Decimal("50"), ge=0)
    # Once revenue is booked, these percentages extend the initial budget.
    revenue_daily_spend_percentage: Decimal = Field(default=Decimal("50"), ge=0, le=100)
    revenue_monthly_spend_percentage: Decimal = Field(default=Decimal("80"), ge=0, le=100)
    max_open_exposure: Decimal = Field(default=Decimal("2000"), ge=0)
    max_daily_purchases: int = Field(default=50, ge=0)
    exposure_window_days: int = Field(default=30, ge=1)

    # --- Human-in-the-loop gates ------------------------------------------
    approval_policy: Literal["auto", "queue", "deny"] = "auto"
    auto_publish_limit: Decimal = Field(default=Decimal("250"), ge=0)
    auto_purchase_limit: Decimal = Field(default=Decimal("200"), ge=0)

    # --- Discovery / execution knobs --------------------------------------
    max_market_pairs: int = Field(default=5, ge=1)
    max_opportunities: int = Field(default=25, ge=1)
    simulation_seed: int = 0

    # --- Paths -------------------------------------------------------------
    data_dir: Path = Path("var/merchant-agent")
    state_dir: Path = Path("var/merchant-agent/state")
    output_dir: Path = Path("var/merchant-agent/runs")
    log_level: str = "INFO"

    # --- UK / cross-border legal controls ---------------------------------
    legal_checks_enabled: bool = True
    allow_cross_border_sales: bool = True
    # Cross-border or regulated sales require an explicit HITL decision.
    legal_review_required: bool = True

    # --- OpenRouter / listing copy ----------------------------------------
    copywriter_backend: Literal["template", "openrouter"] = "template"
    openrouter_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "MERCHANT_AGENT_OPENROUTER_API_KEY", "OPENROUTER_API_KEY"
        ),
    )
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "deepseek/deepseek-v4.1-flash-1017"
    openrouter_app_name: str = "merchant-agent"
    openrouter_site_url: str = "https://github.com/nadeem-bhatti/merchant-agent"
    openrouter_timeout_seconds: float = Field(default=30.0, gt=0)
    openrouter_max_tokens: int = Field(default=800, ge=1)
    openrouter_temperature: float = Field(default=0.4, ge=0, le=2)

    # --- HTTP API ----------------------------------------------------------
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8080, ge=1, le=65535)
    api_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("MERCHANT_AGENT_API_TOKEN", "API_TOKEN"),
    )
    api_cors_origins: list[str] = Field(default_factory=list)

    # --- Live rollout scaffolding -----------------------------------------
    live_adapters: list[str] = Field(default_factory=list)
    market_profiles_file: Path | None = None
    live_http_timeout_seconds: float = Field(default=30.0, gt=0)

    # Live marketplace credentials. All are optional and only used when the
    # corresponding adapter is enabled; simulation ignores them. Conventional
    # names (e.g. EBAY_CLIENT_ID) are accepted alongside the prefixed names.
    ebay_client_id: SecretStr | None = _secret_field("EBAY_CLIENT_ID")
    ebay_client_secret: SecretStr | None = _secret_field("EBAY_CLIENT_SECRET")
    ebay_refresh_token: SecretStr | None = _secret_field("EBAY_REFRESH_TOKEN")
    amazon_lwa_client_id: SecretStr | None = _secret_field("AMAZON_LWA_CLIENT_ID")
    amazon_lwa_client_secret: SecretStr | None = _secret_field("AMAZON_LWA_CLIENT_SECRET")
    amazon_refresh_token: SecretStr | None = _secret_field("AMAZON_REFRESH_TOKEN")
    amazon_seller_id: str | None = _text_field("AMAZON_SELLER_ID")
    amazon_aws_access_key_id: SecretStr | None = _secret_field("AMAZON_AWS_ACCESS_KEY_ID")
    amazon_aws_secret_access_key: SecretStr | None = _secret_field("AMAZON_AWS_SECRET_ACCESS_KEY")
    amazon_aws_region: str | None = _text_field("AMAZON_AWS_REGION")
    aliexpress_app_key: SecretStr | None = _secret_field("ALIEXPRESS_APP_KEY")
    aliexpress_app_secret: SecretStr | None = _secret_field("ALIEXPRESS_APP_SECRET")
    aliexpress_access_token: SecretStr | None = _secret_field("ALIEXPRESS_ACCESS_TOKEN")
    temu_app_key: SecretStr | None = _secret_field("TEMU_APP_KEY")
    temu_app_secret: SecretStr | None = _secret_field("TEMU_APP_SECRET")
    temu_access_token: SecretStr | None = _secret_field("TEMU_ACCESS_TOKEN")
    onbuy_api_key: SecretStr | None = _secret_field("ONBUY_API_KEY")
    onbuy_api_secret: SecretStr | None = _secret_field("ONBUY_API_SECRET")
    etsy_keystring: SecretStr | None = _secret_field("ETSY_KEYSTRING")
    etsy_shared_secret: SecretStr | None = _secret_field("ETSY_SHARED_SECRET")
    etsy_refresh_token: SecretStr | None = _secret_field("ETSY_REFRESH_TOKEN")
    etsy_shop_id: str | None = _text_field("ETSY_SHOP_ID")
    stockx_api_key: SecretStr | None = _secret_field("STOCKX_API_KEY")
    stockx_api_secret: SecretStr | None = _secret_field("STOCKX_API_SECRET")
    reverb_access_token: SecretStr | None = _secret_field("REVERB_ACCESS_TOKEN")
    mercadolibre_client_id: SecretStr | None = _secret_field("MERCADOLIBRE_CLIENT_ID")
    mercadolibre_client_secret: SecretStr | None = _secret_field("MERCADOLIBRE_CLIENT_SECRET")
    mercadolibre_refresh_token: SecretStr | None = _secret_field("MERCADOLIBRE_REFRESH_TOKEN")
    rakuten_service_secret: SecretStr | None = _secret_field("RAKUTEN_SERVICE_SECRET")
    rakuten_license_key: SecretStr | None = _secret_field("RAKUTEN_LICENSE_KEY")
    allegro_client_id: SecretStr | None = _secret_field("ALLEGRO_CLIENT_ID")
    allegro_client_secret: SecretStr | None = _secret_field("ALLEGRO_CLIENT_SECRET")
    allegro_refresh_token: SecretStr | None = _secret_field("ALLEGRO_REFRESH_TOKEN")

    # --- Live order poller -------------------------------------------------
    poller_enabled: bool = True
    poller_interval_seconds: int = Field(default=60, ge=10)
    poller_initial_delay_seconds: int = Field(default=10, ge=0)
    poller_lookback_minutes: int = Field(default=60, ge=1)

    # --- 24/7 scheduler (API process) -------------------------------------
    scheduler_enabled: bool = False
    scheduler_interval_seconds: int = Field(default=900, ge=10)
    scheduler_initial_delay_seconds: int = Field(default=30, ge=0)
    scheduler_order_count: int = Field(default=3, ge=0)
    scheduler_scenario: Literal["happy", "price_spike", "stockout"] = "happy"
    scheduler_regions: list[str] = Field(default_factory=lambda: ["GB"])
    scheduler_categories: list[str] = Field(default_factory=list)

    def thresholds(self) -> Thresholds:
        return Thresholds(
            min_roi_percentage=self.min_roi_percentage,
            min_net_profit=self.min_net_profit,
            min_seller_rating=self.min_seller_rating,
            min_stock_depth=self.min_stock_depth,
            max_source_delivery_days=self.max_source_delivery_days,
            budget_per_order=self.budget_per_order,
            currency=self.currency,
        )

    def live_credentials_for(self, slug: str) -> dict[str, str]:
        """Return configured credential values for a live adapter.

        Only non-empty values are returned; adapters decide which keys they
        require and must fail closed if a mandatory credential is missing.
        """
        credentials: dict[str, str] = {}
        for credential_name, attribute in _LIVE_CREDENTIAL_FIELDS.get(slug, {}).items():
            value = getattr(self, attribute, None)
            if isinstance(value, SecretStr):
                value = value.get_secret_value()
            if value:
                credentials[credential_name] = str(value)
        return credentials

    def ensure_directories(self) -> None:
        for path in (self.data_dir, self.state_dir, self.output_dir):
            path.mkdir(parents=True, exist_ok=True)
