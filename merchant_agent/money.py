"""Decimal money helpers.

All financial arithmetic in this project uses :class:`~decimal.Decimal`.
Floats are only accepted at input boundaries and converted via ``str`` so
binary floating point noise never reaches a margin calculation.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
BASIS_POINT = Decimal("0.0001")
ZERO = Decimal("0")


def dec(value: object) -> Decimal:
    """Convert a value to Decimal without inheriting float artefacts."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):  # bool is an int; reject it explicitly
        raise TypeError("booleans are not valid monetary values")
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, str):
        return Decimal(value.strip())
    raise TypeError(f"cannot convert {type(value).__name__} to Decimal")


def money(value: object) -> Decimal:
    """Quantize to a currency amount (half-up)."""
    return dec(value).quantize(CENT, rounding=ROUND_HALF_UP)


def rate(value: object) -> Decimal:
    """Quantize a fee/rate to four decimal places."""
    return dec(value).quantize(BASIS_POINT, rounding=ROUND_HALF_UP)


def percentage(value: object) -> Decimal:
    """Quantize a percentage number (25.5 == 25.5%) to two decimals."""
    return dec(value).quantize(CENT, rounding=ROUND_HALF_UP)


def ceil_money(value: object) -> Decimal:
    """Round up to the next cent (never under-price a listing)."""
    return dec(value).quantize(CENT, rounding=ROUND_CEILING)


def format_money(value: object, currency: str = "USD") -> str:
    """Format for human-readable summaries (``$1,234.56``)."""
    amount = money(value)
    symbol = {"USD": "$", "EUR": "€", "GBP": "£"}.get(currency, f"{currency} ")
    return f"{symbol}{amount:,.2f}"


def format_percentage(value: object) -> str:
    return f"{percentage(value):.2f}%"
