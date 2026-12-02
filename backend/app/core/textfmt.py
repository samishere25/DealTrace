"""Text formatting that matches the frontend's lib/format.ts, for sentences the API returns."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

MINUS = chr(0x2212)  # the frontend writes negative amounts with a real minus sign


def money(value: Decimal | int) -> str:
    v = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"-${abs(v):,.2f}" if v < 0 else f"${v:,.2f}"


def signed_money(value: Decimal | int) -> str:
    v = Decimal(value)
    if v == 0:
        return money(0)
    return f"{'+' if v > 0 else MINUS}{money(abs(v))}"


def apr(value: Decimal | float) -> str:
    """7.9 -> 7.9%, 7 -> 7.0%, 7.25 -> 7.25%."""
    s = f"{Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"
    return f"{s[:-1] if s.endswith('0') else s}%"


def percent(ratio: Decimal, decimals: int = 0) -> str:
    q = Decimal(1).scaleb(-decimals)
    return f"{(ratio * 100).quantize(q, rounding=ROUND_HALF_UP)}%"


def lower_first(text: str) -> str:
    first = text.split(" ")[0] if text else ""
    if len(first) > 1 and first == first.upper():
        return text
    return text[:1].lower() + text[1:]


def join_and(parts: list[str]) -> str:
    if len(parts) <= 1:
        return parts[0] if parts else ""
    return f"{', '.join(parts[:-1])} and {parts[-1]}"
