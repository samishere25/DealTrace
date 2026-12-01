"""Decimal helpers. Money is never a float (spec section 4).

Money is NUMERIC(12,2) and is written as a string with 2 decimals in payloads and hashes.
Rates are NUMERIC(6,3) in percent and are written with 3 decimals. Ratios are NUMERIC(8,4).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext

CENT = Decimal("0.01")
RATE_STEP = Decimal("0.001")
RATIO_STEP = Decimal("0.0001")
PRECISION = 28

DecimalInput = Decimal | str | int


def to_decimal(value: DecimalInput) -> Decimal:
    """Convert a str, int or Decimal. Floats (and bools) are rejected, so binary rounding never leaks in."""
    if isinstance(value, bool) or not isinstance(value, Decimal | str | int):
        raise TypeError(f"money and rates must be Decimal, str or int, not {type(value).__name__}")
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"not a decimal number: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"not a finite decimal number: {value!r}")
    return result


def quantize_money(value: DecimalInput) -> Decimal:
    """Round to cents with ROUND_HALF_UP (spec 10.1: only at the final step)."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def quantize_rate(value: DecimalInput) -> Decimal:
    return to_decimal(value).quantize(RATE_STEP, rounding=ROUND_HALF_UP)


def quantize_ratio(value: DecimalInput) -> Decimal:
    return to_decimal(value).quantize(RATIO_STEP, rounding=ROUND_HALF_UP)


def money_str(value: DecimalInput) -> str:
    """'1234.5' -> '1234.50'. Plain notation, never exponent form."""
    return format(quantize_money(value), "f")


def rate_str(value: DecimalInput) -> str:
    """'7.9' -> '7.900'."""
    return format(quantize_rate(value), "f")


def ratio_str(value: DecimalInput) -> str:
    return format(quantize_ratio(value), "f")


@contextmanager
def money_context() -> Iterator[Context]:
    """Decimal context for finance arithmetic: precision 28, ROUND_HALF_UP."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_UP
        yield ctx
