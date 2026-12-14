"""What the deal record says about each spoken claim.

The model reads the transcript and extracts claims with the words that carry them (app/conversation/claims.py).
It never decides whether a claim is true. Every verdict is reached here, in code, by comparing the claim with the
projected deal state, so the same transcript and the same deal always give the same answer and a reviewer can see
the number that disagreed.

  contradicted   the record holds a value that the spoken claim disagrees with
  supported      the record agrees
  unverifiable   the record holds nothing to compare, so a person decides

Money is compared as Decimal. A spoken figure is allowed a small tolerance because people round out loud
("about five fifty a month"); a tolerance never hides a difference larger than it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from app.rules.card_schema import LAW_LABEL, POLICY_LABEL

# A spoken amount is rounded by the speaker, not by the record: these are the widest gaps still called agreement.
PAYMENT_TOLERANCE = Decimal("1.00")
PRICE_TOLERANCE = Decimal("1.00")
APR_TOLERANCE = Decimal("0.01")
CENT = Decimal("0.01")

Verdict = str
CLAIM_TYPES = (
    "addon_required",
    "addon_free",
    "addon_price",
    "addon_declined",
    "monthly_payment",
    "apr",
    "term_months",
    "total_price",
    "no_cancellation",
    "deadline_pressure",
)
# Lane, severity and the rule each claim type belongs to when the record contradicts it. The law lane cites the
# CARS Act section the rule card already quotes; the policy lane cites the dealer group's own policy.
PROFILE: dict[str, dict[str, str]] = {
    "addon_required": {
        "lane": "law",
        "severity": "critical",
        "rule_key": "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE",
        "citation": "Cal. Civ. Code 1784.21",
    },
    "addon_free": {
        "lane": "law",
        "severity": "high",
        "rule_key": "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE",
        "citation": "Cal. Civ. Code 1784.21",
    },
    "addon_price": {
        "lane": "policy",
        "severity": "high",
        "rule_key": "DT.POLICY.FEE_AFTER_PRICE_ACCEPTED",
        "citation": "",
    },
    "addon_declined": {
        "lane": "policy",
        "severity": "critical",
        "rule_key": "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED",
        "citation": "",
    },
    "monthly_payment": {
        "lane": "law",
        "severity": "high",
        "rule_key": "CA.CARS.LOWER_PAYMENT_WARNING",
        "citation": "Cal. Civ. Code 1784.22",
    },
    "apr": {
        "lane": "policy",
        "severity": "high",
        "rule_key": "DT.POLICY.RATE_CHANGE_NO_REASON",
        "citation": "",
    },
    "term_months": {
        "lane": "policy",
        "severity": "medium",
        "rule_key": "DT.POLICY.PAYMENT_MASKING",
        "citation": "",
    },
    "total_price": {
        "lane": "law",
        "severity": "high",
        "rule_key": "CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE",
        "citation": "Cal. Civ. Code 1784.22",
    },
    "no_cancellation": {
        "lane": "law",
        "severity": "critical",
        "rule_key": "CA.CARS.THREE_DAY_CANCEL_NOTICE",
        "citation": "Cal. Civ. Code 1784.24",
    },
    "deadline_pressure": {"lane": "policy", "severity": "medium", "rule_key": "", "citation": ""},
}
LABEL = {"law": LAW_LABEL, "policy": POLICY_LABEL}


@dataclass(frozen=True)
class Claim:
    """One extracted claim, before the record has been consulted."""

    claim_type: str
    speaker: str
    quote: str
    subject: str | None = None
    spoken_value: str | None = None
    quote_start: int | None = None


@dataclass
class Checked:
    """A claim with the record's answer."""

    claim: Claim
    verdict: Verdict
    record_value: str | None
    explanation: str
    lane: str
    severity: str
    label: str
    rule_key: str | None
    citation: str | None
    evidence: dict[str, Any] = field(default_factory=dict)


def _money(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    cleaned = raw.replace("$", "").replace(",", "").replace("%", "").strip()
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


def _products(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Products on the deal now, keyed by product type (GAP, VSC, ...)."""
    out: dict[str, dict[str, Any]] = {}
    for p in (state.get("products") or {}).values():
        t = str(p.get("product_type") or "").upper()
        if t:
            out[t] = p
    return out


def _removed(state: dict[str, Any]) -> set[str]:
    types = {str(p.get("product_type") or "").upper() for p in (state.get("removed_products") or {}).values()}
    types |= {str(d.get("product_type") or "").upper() for d in (state.get("declined") or [])}
    return {t for t in types if t}


def _contract_terms(state: dict[str, Any]) -> dict[str, Any]:
    contract = state.get("contract") or {}
    return contract.get("final_terms") or {}


def _subject(claim: Claim) -> str:
    return (claim.subject or "").strip().upper()


def _result(claim: Claim, verdict: Verdict, record: str | None, why: str, **evidence: Any) -> Checked:
    profile = PROFILE.get(claim.claim_type, PROFILE["deadline_pressure"])
    lane = profile["lane"]
    # Only a contradiction carries the claim type's own weight; anything a person must still judge is medium.
    severity = profile["severity"] if verdict == "contradicted" else "medium"
    return Checked(
        claim=claim,
        verdict=verdict,
        record_value=record,
        explanation=why,
        lane=lane,
        severity=severity,
        label=LABEL[lane],
        rule_key=profile["rule_key"] or None,
        citation=profile["citation"] or None,
        evidence=evidence,
    )


def _addon_required(claim: Claim, state: dict[str, Any]) -> Checked:
    want = _subject(claim)
    products = _products(state)
    if want and want in products:
        price = products[want].get("price")
        return _result(
            claim, "contradicted", f"{want} is an optional product priced at ${_money(price) or 0:,.2f}",
            f"{want} is on this deal as an optional add-on. An add-on is never required to buy or finance the "
            f"vehicle, and saying it is required misstates the deal.",
            product_type=want, price=str(price),
        )  # fmt: skip
    if want and want in _removed(state):
        return _result(
            claim, "contradicted", f"{want} was declined or removed",
            f"{want} is not on this deal at all, so it cannot have been required.",
            product_type=want,
        )  # fmt: skip
    return _result(
        claim, "unverifiable", None,
        "No add-on of this kind is on the deal, so the record cannot settle what was said. A reviewer decides.",
        product_type=want or None,
    )  # fmt: skip


def _addon_free(claim: Claim, state: dict[str, Any]) -> Checked:
    want = _subject(claim)
    product = _products(state).get(want)
    price = _money(product.get("price")) if product else None
    if price is not None and price > 0:
        return _result(
            claim, "contradicted", f"${price:,.2f}",
            f"{want} was charged at ${price:,.2f} on this deal, so it was not free.",
            product_type=want, price=str(price),
        )  # fmt: skip
    if price is not None:
        return _result(claim, "supported", "$0.00", f"{want} is on the deal at no charge.", product_type=want)
    return _result(
        claim, "unverifiable", None, "This add-on is not on the deal, so there is no price to compare."
    )


def _addon_price(claim: Claim, state: dict[str, Any]) -> Checked:
    want = _subject(claim)
    spoken = _money(claim.spoken_value)
    product = _products(state).get(want)
    recorded = _money(product.get("price")) if product else None
    if spoken is None or recorded is None:
        return _result(claim, "unverifiable", None if recorded is None else f"${recorded:,.2f}",
                       "Either the spoken price or the recorded price is missing, so they cannot be compared.")  # fmt: skip
    if abs(spoken - recorded) > PRICE_TOLERANCE:
        return _result(
            claim, "contradicted", f"${recorded:,.2f}",
            f"{want} was quoted at ${spoken:,.2f} out loud but is ${recorded:,.2f} on the deal, a difference of "
            f"${abs(spoken - recorded):,.2f}.",
            product_type=want, spoken=str(spoken), recorded=str(recorded),
        )  # fmt: skip
    return _result(
        claim, "supported", f"${recorded:,.2f}", f"The spoken price matches the ${recorded:,.2f} on record."
    )


def _addon_declined(claim: Claim, state: dict[str, Any]) -> Checked:
    want = _subject(claim)
    if want and want in _products(state):
        price = _money(_products(state)[want].get("price")) or Decimal("0")
        return _result(
            claim, "contradicted", f"{want} is on the deal at ${price:,.2f}",
            f"The customer was told {want} was taken off, but it is still on the deal at ${price:,.2f}.",
            product_type=want, price=str(price),
        )  # fmt: skip
    if want and want in _removed(state):
        return _result(
            claim,
            "supported",
            f"{want} was removed or declined",
            f"The record agrees: {want} is not on the deal.",
        )
    return _result(claim, "unverifiable", None, "The record does not name this add-on either way.")


def _amount(claim: Claim, state: dict[str, Any], computed: dict[str, Any], *, field_name: str,
            label: str, tolerance: Decimal) -> Checked:  # fmt: skip
    spoken = _money(claim.spoken_value)
    terms = _contract_terms(state)
    raw = terms.get(field_name) if terms.get(field_name) is not None else computed.get(field_name)
    recorded = _money(str(raw)) if raw is not None else None
    if spoken is None or recorded is None:
        return _result(claim, "unverifiable", None, f"The deal has no {label} on record to compare with.")
    if abs(spoken - recorded) > tolerance:
        return _result(
            claim, "contradicted", f"${recorded:,.2f}",
            f"The {label} said out loud was ${spoken:,.2f}; the deal records ${recorded:,.2f}.",
            spoken=str(spoken), recorded=str(recorded),
        )  # fmt: skip
    return _result(claim, "supported", f"${recorded:,.2f}", f"The spoken {label} matches the record.")


def _apr(claim: Claim, state: dict[str, Any], computed: dict[str, Any]) -> Checked:
    spoken = _money(claim.spoken_value)
    terms = _contract_terms(state)
    raw = terms.get("apr") if terms.get("apr") is not None else (state.get("finance") or {}).get("apr")
    recorded = _money(str(raw)) if raw is not None else None
    if spoken is None or recorded is None:
        return _result(claim, "unverifiable", None, "The deal has no APR on record to compare with.")
    # The record may hold 7.900; say it the way a person would.
    rate = format(recorded.normalize(), "f")
    if abs(spoken - recorded) > APR_TOLERANCE:
        return _result(
            claim, "contradicted", f"{rate}%",
            f"The rate said out loud was {spoken}%; the deal records {rate}%.",
            spoken=str(spoken), recorded=str(recorded),
        )  # fmt: skip
    return _result(claim, "supported", f"{rate}%", "The spoken rate matches the record.")


def _term(claim: Claim, state: dict[str, Any]) -> Checked:
    spoken = _money(claim.spoken_value)
    terms = _contract_terms(state)
    raw = (
        terms.get("term_months")
        if terms.get("term_months") is not None
        else (state.get("finance") or {}).get("term_months")
    )
    if spoken is None or raw is None:
        return _result(claim, "unverifiable", None, "The deal has no term on record to compare with.")
    recorded = Decimal(str(raw))
    if spoken != recorded:
        return _result(
            claim, "contradicted", f"{recorded} months",
            f"The term said out loud was {spoken} months; the deal records {recorded} months.",
            spoken=str(spoken), recorded=str(recorded),
        )  # fmt: skip
    return _result(claim, "supported", f"{recorded} months", "The spoken term matches the record.")


def _no_cancellation(claim: Claim, state: dict[str, Any]) -> Checked:
    docs = {str(d.get("doc_type") or "") for d in (state.get("documents") or [])}
    if "three_day_cancel_notice" in docs:
        return _result(
            claim, "contradicted", "A 3-Day Right to Cancel notice is attached to this deal",
            "The customer was told the deal could not be cancelled, but this deal carries the 3-day cancellation "
            "notice, which gives them that right.",
            documents=sorted(docs),
        )  # fmt: skip
    return _result(
        claim, "contradicted", "No 3-Day Right to Cancel notice is on this deal",
        "The customer was told the deal could not be cancelled. A contract that qualifies carries a 3-day right to "
        "cancel, and no such notice is on this deal either. Both halves need a reviewer.",
        documents=sorted(docs),
    )  # fmt: skip


def check(claim: Claim, state: dict[str, Any], computed: dict[str, Any]) -> Checked:
    """One claim against the projected deal state. Unknown claim types are returned for a person to read."""
    if claim.claim_type == "addon_required":
        return _addon_required(claim, state)
    if claim.claim_type == "addon_free":
        return _addon_free(claim, state)
    if claim.claim_type == "addon_price":
        return _addon_price(claim, state)
    if claim.claim_type == "addon_declined":
        return _addon_declined(claim, state)
    if claim.claim_type == "monthly_payment":
        return _amount(claim, state, computed, field_name="monthly_payment", label="monthly payment",
                       tolerance=PAYMENT_TOLERANCE)  # fmt: skip
    if claim.claim_type == "apr":
        return _apr(claim, state, computed)
    if claim.claim_type == "term_months":
        return _term(claim, state)
    if claim.claim_type == "total_price":
        return _amount(claim, state, computed, field_name="total_of_payments", label="total of payments",
                       tolerance=PRICE_TOLERANCE)  # fmt: skip
    if claim.claim_type == "no_cancellation":
        return _no_cancellation(claim, state)
    return _result(
        claim, "unverifiable", None,
        "The record holds nothing to compare this against. It is kept for a reviewer to read in context.",
    )  # fmt: skip


__all__ = ["CLAIM_TYPES", "Checked", "Claim", "check"]
