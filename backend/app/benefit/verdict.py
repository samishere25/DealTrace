"""Benefit checks per product (frontend BenefitCheck). The bands are the frontend seed's, so the UI reads the same;
GAP and VSC are fed by the simulators (spec 10.3). These describe how DealTrace weighs the inputs; they are not
legal thresholds.

GAP: loan-to-value at signing (amount financed / vehicle price) bands 0.9 and 0.8, but a simulated payout of zero
always means little or no benefit, and a second GAP on the deal means little or no benefit.
VSC: share of the contract months already covered by the factory warranty: 0 likely, under 0.6 partial, else little.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from app.core import textfmt as fmt
from app.events.schemas import FRONTEND_PRODUCT_CODE

ZERO = Decimal("0")
NONE_ON_FILE = "None on file"


def _d(v: Any) -> Decimal:
    return Decimal(str(v)) if v not in (None, "") else ZERO


def _clamp(v: Decimal, lo: int, hi: int) -> int:
    return int(max(Decimal(lo), min(Decimal(hi), v)).to_integral_value())


def check_product(
    deal_id: str, product: dict[str, Any], state: dict[str, Any], computed: dict[str, Any],
    benefit: Callable[[str], dict[str, Any] | None],
) -> dict[str, Any]:  # fmt: skip
    ptype = product["product_type"]
    code = FRONTEND_PRODUCT_CODE.get(ptype, ptype)
    price = _d(state.get("vehicle_price"))
    financed = _d(computed.get("amount_financed"))
    ltv = (financed / price) if price else ZERO
    trade = state.get("trade_in") or {}
    negative = max(ZERO, _d(trade.get("payoff")) - _d(trade.get("acv")))
    same_type = [p for p in state.get("products", {}).values() if p.get("product_type") == ptype]
    existing = (
        f"Second {code} product on this deal"
        if len(same_type) > 1 and ptype in ("GAP", "VSC")
        else NONE_ON_FILE
    )
    overlap = 0
    pct = fmt.percent(ltv)
    reasons: list[str]

    if ptype == "GAP":
        sim = benefit("gap")
        payout = sim["max_expected_payout"] if sim else None
        score = _clamp(40 + (ltv - Decimal("0.7")) * 200 + (6 if negative > 0 else 0), 6, 96)
        if existing != NONE_ON_FILE:
            verdict, score = "Little or no benefit", 17
            reasons = ["A second GAP product is already on this deal", f"Loan-to-value {pct} at signing"]
        elif payout is not None and payout <= 0:
            verdict, score = "Little or no benefit", min(score, 12)
            reasons = [f"Loan-to-value {pct}; the simulated payout is $0.00 in every month of the loan",
                       "The vehicle value stays above the loan balance under the stated depreciation assumptions"]  # fmt: skip
        else:
            verdict = (
                "Likely benefit"
                if ltv >= Decimal("0.9")
                else "Partial benefit"
                if ltv >= Decimal("0.8")
                else "Little or no benefit"
            )
            if verdict == "Likely benefit":
                reasons = [f"Loan-to-value {pct} at signing; a total loss in the first years would likely leave a "
                           "balance above the insurance payout", "No existing loan payoff coverage on file"]  # fmt: skip
            elif verdict == "Partial benefit":
                reasons = [f"Loan-to-value {pct}; a gap is possible only in the first part of the loan",
                           "No existing loan payoff coverage on file"]  # fmt: skip
            else:
                reasons = [f"Loan-to-value {pct}; the insurance payout would likely cover the balance",
                           f"Down payment {fmt.money(_d(state.get('down_payment')))} reduces the shortfall a GAP waiver protects against"]  # fmt: skip
            if payout is not None:
                reasons.append(
                    f"Simulated maximum payout {fmt.money(payout)} over {sim['months_with_benefit'] if sim else 0} months"
                )
    elif ptype == "VSC":
        sim = benefit("vsc")
        term = int(product.get("term_months") or 0)
        overlap = int(sim["overlap_months"]) if sim else 0
        ratio = Decimal(overlap) / Decimal(term) if term else ZERO
        score = int((87 - ratio * 76).to_integral_value())
        verdict = (
            "Likely benefit"
            if ratio == 0
            else "Partial benefit"
            if ratio < Decimal("0.6")
            else "Little or no benefit"
        )
        miles = f"{int(product.get('term_miles') or 0):,}"
        if overlap == 0:
            reasons = ["Factory warranty has expired; the contract covers repairs from day one",
                       f"Coverage runs {term} months / {miles} miles"]  # fmt: skip
        else:
            second = (f"Coverage after month {overlap} adds protection through {miles} miles" if ratio < Decimal("0.6")
                      else f"Only {term - overlap} months of coverage fall outside the factory warranty")  # fmt: skip
            reasons = [f"Factory warranty covers the first {overlap} of {term} contract months", second]
    elif ptype == "TIRE_WHEEL":
        verdict, score = "Likely benefit", 71
        reasons = [
            "Not covered by the factory warranty",
            "Road hazard claims are common in the first three years",
        ]
    elif ptype == "APPEARANCE":
        verdict, score = "Partial benefit", 52
        reasons = ["Cosmetic coverage only", "Claims require documented incidents"]
    elif ptype == "MAINTENANCE":
        new = (state.get("vehicle") or {}).get("condition") == "new"
        verdict, score = ("Likely benefit", 68) if new else ("Partial benefit", 57)
        reasons = [f"Covers scheduled maintenance for {product.get('term_months') or 0} months",
                   "Value depends on servicing at a Harborline rooftop"]  # fmt: skip
    else:
        verdict, score = "Partial benefit", 38
        reasons = ["Benefit limited to the theft deductible credit"]
    return {
        "deal_id": deal_id, "product_code": code, "verdict": verdict, "score": score, "reasons": reasons,
        "inputs": {"ltv": float(ltv.quantize(Decimal("0.001"))), "negative_equity": negative.quantize(Decimal("0.01")),
                   "warranty_overlap_months": overlap,
                   "existing_coverage": existing if ptype in ("GAP", "VSC") else NONE_ON_FILE},
    }  # fmt: skip


def benefit_checks(
    deal_id: str, state: dict[str, Any], computed: dict[str, Any], benefit: Callable[[str], dict[str, Any] | None],
) -> list[dict[str, Any]]:  # fmt: skip
    products = sorted(state.get("products", {}).values(), key=lambda p: p.get("added_seq", 0))
    return [check_product(deal_id, p, state, computed, benefit) for p in products]
