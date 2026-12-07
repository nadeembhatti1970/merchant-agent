"""Domain errors with stable, actionable messages."""

from __future__ import annotations


class MerchantAgentError(Exception):
    """Base class for all project errors."""


class LiveModeUnavailable(MerchantAgentError):
    """Live mode needs real marketplace credentials and adapters."""


class ProductNotFound(MerchantAgentError):
    pass


class OutOfStock(MerchantAgentError):
    pass


class PriceLimitExceeded(MerchantAgentError):
    """A purchase would exceed ``max_buy_price`` (margin protection)."""


class AddressNotSupported(MerchantAgentError):
    pass


class InvalidOrder(MerchantAgentError):
    pass


class DuplicatePurchase(MerchantAgentError):
    """Idempotency guard: this destination order was already fulfilled."""
