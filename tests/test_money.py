from __future__ import annotations

from decimal import Decimal

import pytest

from merchant_agent.money import ceil_money, dec, format_money, money, percentage, rate


def test_dec_uses_string_for_floats() -> None:
    assert dec(0.1) == Decimal("0.1")
    assert dec(10) == Decimal("10")
    assert dec("1.25") == Decimal("1.25")


def test_dec_rejects_booleans() -> None:
    with pytest.raises(TypeError):
        dec(True)


def test_money_half_up_and_ceil() -> None:
    assert money("1.005") == Decimal("1.01")
    assert money("1.004") == Decimal("1.00")
    assert ceil_money("1.001") == Decimal("1.01")
    assert money(2.5) == Decimal("2.50")


def test_rate_and_percentage_quantization() -> None:
    assert rate("0.123456") == Decimal("0.1235")
    assert percentage("12.3456") == Decimal("12.35")


def test_format_money_and_percentage() -> None:
    assert format_money("1234.5") == "$1,234.50"
    assert format_money("10", "EUR") == "€10.00"
    assert format_money("10", "CAD") == "CAD 10.00"
