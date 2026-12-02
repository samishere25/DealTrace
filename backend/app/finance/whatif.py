"""What-if (frontend WhatIfResult): remove products, change the term or the APR, and compare with the version as
signed. Removing a product lowers the amount financed by its price. Nothing is stored."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.core.money import money_context, quantize_money
from app.events.schemas import DealVersionOut
from app.finance.calc import unrounded_payment


def loan_figures(principal: Decimal, apr: Decimal, term_months: int) -> dict[str, Any]:
    with money_context():
        pmt = unrounded_payment(principal, apr, term_months)
        total = quantize_money(pmt * term_months)
        return {
            "amount_financed": quantize_money(principal), "apr": float(apr), "term_months": term_months,
            "monthly_payment": quantize_money(pmt), "total_of_payments": total,
            "total_interest": quantize_money(total - principal),
        }  # fmt: skip


def what_if(
    version: DealVersionOut, *, remove_products: list[str] | None = None, term_months: int | None = None,
    apr: Decimal | None = None,
) -> dict[str, Any]:  # fmt: skip
    if version.amount_financed is None or version.apr is None or version.term_months is None:
        raise ValueError("this version has no finance terms (cash deal or terms not yet proposed)")
    base_apr = Decimal(str(version.apr))
    base = loan_figures(version.amount_financed, base_apr, version.term_months)
    codes = set(remove_products or [])
    removed = [p for p in version.products if p.code in codes]
    principal = version.amount_financed - sum((p.price for p in removed), Decimal("0"))
    scenario = loan_figures(
        principal, apr if apr is not None else base_apr, term_months or version.term_months
    )
    return {
        "base": base, "scenario": scenario,
        "removed_products": [{"code": p.code, "name": p.name, "price": p.price} for p in removed],
        "difference": {k: scenario[k] - base[k]
                       for k in ("amount_financed", "monthly_payment", "total_of_payments", "total_interest")},
    }  # fmt: skip
