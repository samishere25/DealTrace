"""Finance engine (spec 10.1). Pure functions, Decimal only, precision 28; money is rounded with
ROUND_HALF_UP only at the final step.

    A   = vehicle_price + fees + tax + products - down - (trade_acv - trade_payoff)
    r   = APR / 1200
    pmt = A * r / (1 - (1 + r) ** -n)          (pmt = A / n when r = 0)

amount_financed   A rounded to cents. Tax = vehicle_price x dealer tax rate (products untaxed in v1).
monthly_payment   pmt rounded to cents, computed from the rounded A.
total_of_payments unrounded pmt x n, rounded to cents.
finance_charge    total_of_payments - amount_financed.
ltv               amount_financed / book_value, 4 decimals.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.core.money import money_context, money_str, quantize_money, quantize_ratio, rate_str, ratio_str

ZERO = Decimal("0")
HUNDRED = Decimal("100")


@dataclass(frozen=True)
class FinanceInputs:
    vehicle_price: Decimal
    fees_total: Decimal = ZERO
    tax_rate: Decimal = ZERO  # percent, e.g. 10.000 for San Jose
    products_total: Decimal = ZERO
    down_payment: Decimal = ZERO
    trade_acv: Decimal = ZERO
    trade_payoff: Decimal = ZERO
    apr: Decimal | None = None  # percent; None until finance terms exist
    term_months: int | None = None
    book_value: Decimal | None = None


@dataclass(frozen=True)
class FinanceResult:
    sales_tax: Decimal
    amount_financed: Decimal
    monthly_payment: Decimal | None
    total_of_payments: Decimal | None
    finance_charge: Decimal | None
    ltv: Decimal | None

    def as_strings(self) -> dict[str, str | None]:
        """The `computed` form stored in deal_versions: every value a string (spec 5.2)."""

        def m(v: Decimal | None) -> str | None:
            return money_str(v) if v is not None else None

        return {
            "sales_tax": money_str(self.sales_tax),
            "amount_financed": money_str(self.amount_financed),
            "monthly_payment": m(self.monthly_payment),
            "total_of_payments": m(self.total_of_payments),
            "finance_charge": m(self.finance_charge),
            "ltv": ratio_str(self.ltv) if self.ltv is not None else None,
        }


def sales_tax(vehicle_price: Decimal, tax_rate: Decimal) -> Decimal:
    with money_context():
        return quantize_money(vehicle_price * tax_rate / HUNDRED)


def amount_financed(i: FinanceInputs) -> Decimal:
    with money_context():
        tax = sales_tax(i.vehicle_price, i.tax_rate)
        a = (
            i.vehicle_price
            + i.fees_total
            + tax
            + i.products_total
            - i.down_payment
            - (i.trade_acv - i.trade_payoff)
        )
        return quantize_money(a)


def unrounded_payment(principal: Decimal, apr: Decimal, term_months: int) -> Decimal:
    if term_months <= 0:
        raise ValueError("term_months must be positive")
    if apr < 0:
        raise ValueError("apr must not be negative")
    with money_context():
        if apr == 0:
            return principal / term_months
        r = apr / Decimal(1200)
        return principal * r / (1 - (1 + r) ** -term_months)


def compute(i: FinanceInputs) -> FinanceResult:
    with money_context():
        tax = sales_tax(i.vehicle_price, i.tax_rate)
        a = amount_financed(i)
        ltv = quantize_ratio(a / i.book_value) if i.book_value and i.book_value > 0 else None
        if i.apr is None or not i.term_months or a <= 0:
            return FinanceResult(tax, a, None, None, None, ltv)
        pmt = unrounded_payment(a, i.apr, i.term_months)
        total = quantize_money(pmt * i.term_months)
        return FinanceResult(tax, a, quantize_money(pmt), total, total - a, ltv)


__all__ = ["FinanceInputs", "FinanceResult", "amount_financed", "compute", "rate_str", "unrounded_payment"]
