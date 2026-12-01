from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.money import (
    money_context,
    money_str,
    quantize_money,
    rate_str,
    ratio_str,
    to_decimal,
)


def test_money_string_has_two_decimals() -> None:
    assert money_str("1234.5") == "1234.50"
    assert money_str(Decimal("39402.955")) == "39402.96"  # ROUND_HALF_UP, not banker's rounding
    assert money_str(0) == "0.00"
    assert money_str("1E+3") == "1000.00"  # never exponent form


def test_rate_and_ratio_strings() -> None:
    assert rate_str("7.9") == "7.900"
    assert rate_str("7.9995") == "8.000"
    assert ratio_str("0.92058") == "0.9206"


@pytest.mark.parametrize("bad", [7.9, True, None, [1]])
def test_floats_and_other_types_are_rejected(bad: object) -> None:
    with pytest.raises(TypeError):
        to_decimal(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", ["abc", "NaN", "Infinity", ""])
def test_non_numbers_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        to_decimal(bad)


def test_money_context_uses_half_up() -> None:
    with money_context() as ctx:
        assert ctx.prec == 28
        assert Decimal("2.5").quantize(Decimal("1")) == Decimal("3")


@given(st.decimals(min_value=-(10**9), max_value=10**9, allow_nan=False, allow_infinity=False, places=6))
def test_quantize_is_within_half_a_cent(value: Decimal) -> None:
    q = quantize_money(value)
    assert abs(q - value) <= Decimal("0.005")
    assert q == q.quantize(Decimal("0.01"))
