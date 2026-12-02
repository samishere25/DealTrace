"""GAP payout simulation (spec 10.3): for each month t the loan balance (amortisation schedule) against the vehicle
value; the gap is max(0, balance - value), capped at the product's maximum benefit (or the lender's LTV cap).
A simulation from stated assumptions, never a fact: every result carries its assumptions."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.benefit.depreciation import Rates, value_at
from app.core.money import money_context, quantize_money, ratio_str

GAP_CAP_LTV = Decimal("1.5")  # calibration.yaml gap_cap_ltv


def balance_after(principal: Decimal, apr: Decimal, term: int, month: int) -> Decimal:
    with money_context():
        if month >= term:
            return Decimal(0)
        if apr == 0:
            return principal * (term - month) / term
        r = apr / Decimal(1200)
        growth = (1 + r) ** month
        pmt = principal * r / (1 - (1 + r) ** -term)
        return principal * growth - pmt * (growth - 1) / r


def simulate(
    *, amount_financed: Decimal, apr: Decimal, term_months: int, book_value: Decimal, rates: Rates,
    max_benefit: Decimal | None = None, cap_ltv: Decimal = GAP_CAP_LTV,
) -> dict[str, Any]:  # fmt: skip
    curve = []
    best = Decimal(0)
    months_with = 0
    with money_context():
        for m in range(1, term_months + 1):
            bal = balance_after(amount_financed, apr, term_months, m)
            val = value_at(book_value, rates, m)
            gap = max(Decimal(0), min(bal, cap_ltv * val) - val)
            if max_benefit is not None:
                gap = min(gap, max_benefit)
            if gap > 0:
                months_with += 1
            best = max(best, gap)
            curve.append({"month": m, "balance": str(quantize_money(bal)), "value": str(quantize_money(val)),
                          "gap": str(quantize_money(gap))})  # fmt: skip
    return {
        "max_expected_payout": quantize_money(best),
        "months_with_benefit": months_with,
        "curve": curve,
        "assumptions": {
            "depreciation_first_year": ratio_str(rates.first_year),
            "depreciation_later_years": ratio_str(rates.later),
            "depreciation_source": rates.source,
            "cap": f"max benefit {max_benefit}" if max_benefit is not None else f"{cap_ltv} x vehicle value",
            "balance": "amortisation schedule at the contract APR",
        },
    }
