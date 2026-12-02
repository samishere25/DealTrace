"""Evaluate one rule card against one deal version (spec 9).

applies_to false -> not_applicable; check True -> fire; False -> pass; unknown -> insufficient_data; an exception
-> error. The rule version used is the one whose effective range contains the deal's date_basis date, taken in
America/Los_Angeles. The evaluator is pure: the findings pipeline (phase 7) loads the deal and stores the results.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol, TypeVar
from zoneinfo import ZoneInfo

from app.core.otel import span
from app.rules import card_schema as cs
from app.rules.check_library import Outcome, evaluate
from app.rules.check_library.context import ABSENT, MISSING, DealContext, as_number

EVALUATOR_VERSION = "evaluator-1"
PT = ZoneInfo("America/Los_Angeles")
Result = Literal["fire", "pass", "not_applicable", "insufficient_data", "error"]
Transaction = Literal["retail_installment", "lease", "cash"]
_PLACEHOLDER = re.compile(r"\{([^{}]+)\}")
_MONEY_SUFFIXES = (".price", "_price", "_total", ".total_of_payments", ".finance_charge", ".amount_financed")


@dataclass(frozen=True)
class DealFacts:
    """What applies_to and date_basis need, read from the deal state."""

    dealer_state: str
    transaction: Transaction
    vehicle_condition: str | None
    gvwr_lbs: int | None
    deal_created_at: datetime | None
    price_accepted_at: datetime | None
    contract_signed_at: datetime | None

    def basis_date(self, basis: str) -> date | None:
        at: datetime | None = getattr(self, basis)
        return at.astimezone(PT).date() if at else None


def _parse_at(v: Any) -> datetime | None:
    if not v:
        return None
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def facts_from_state(state: dict[str, Any], dealer_state: str, deal_created_at: datetime | None) -> DealFacts:
    """Cash when no APR was agreed or the signed contract has no finance terms; the catalog has no lease events."""
    vehicle = state.get("vehicle") or {}
    contract = state.get("contract") or {}
    financed = state.get("finance", {}).get("apr") is not None
    if contract:
        financed = bool(contract.get("final_terms"))
    return DealFacts(
        dealer_state=dealer_state,
        transaction="retail_installment" if financed else "cash",
        vehicle_condition=vehicle.get("condition"),
        gvwr_lbs=vehicle.get("gvwr_lbs"),
        deal_created_at=deal_created_at,
        price_accepted_at=_parse_at((state.get("price_accepted") or {}).get("at")),
        contract_signed_at=_parse_at(contract.get("at")),
    )


def applies(card: cs.RuleCard, facts: DealFacts) -> tuple[bool, str]:
    a = card.applies_to
    if facts.dealer_state not in a.dealer_state:
        return False, f"dealer state {facts.dealer_state} is outside {a.dealer_state}"
    if facts.transaction not in a.transaction:
        return False, f"{facts.transaction} deals are outside the rule"
    if facts.vehicle_condition is not None and facts.vehicle_condition not in a.vehicle.condition:
        return False, f"{facts.vehicle_condition} vehicles are outside the rule"
    if (
        a.vehicle.gvwr_lbs_max is not None
        and facts.gvwr_lbs is not None
        and facts.gvwr_lbs > a.vehicle.gvwr_lbs_max
    ):
        return False, f"GVWR {facts.gvwr_lbs} lbs is above {a.vehicle.gvwr_lbs_max} lbs"
    return True, "in scope"


class VersionLike(Protocol):
    @property
    def effective_from(self) -> date: ...
    @property
    def effective_to(self) -> date | None: ...


V = TypeVar("V", bound=VersionLike)


def select_version(versions: Sequence[V], on: date) -> V | None:
    """The version in force on the date: effective_from <= on < effective_to (spec 8.2)."""
    for v in versions:
        if v.effective_from <= on and (v.effective_to is None or on < v.effective_to):
            return v
    return None


@dataclass
class RuleResult:
    rule_key: str
    result: Result
    evidence: dict[str, Any]
    exposure_usd: Decimal | None = None
    title: str | None = None
    explanation: str | None = None
    label: str | None = None
    severity: str | None = None
    basis_date: date | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def params_of(card: cs.RuleCard, overrides: dict[str, str] | None = None) -> dict[str, Any]:
    """Card parameters as values; a dealer group may tune a tunable parameter (spec 13.4)."""
    out: dict[str, Any] = {}
    for name, p in card.parameters.items():
        raw = (overrides or {}).get(name, p.value) if p.tunable else p.value
        if p.type == "bool":
            out[name] = raw.lower() == "true"
        elif p.type in ("int", "days"):
            out[name] = int(raw)
        else:
            out[name] = Decimal(raw)
    return out


def _fmt(value: Any, path: str, card: cs.RuleCard) -> str:
    if value is ABSENT or value is MISSING:
        return "(not recorded)"
    money = path.endswith(_MONEY_SUFFIXES)
    if path.startswith("param."):
        p = card.parameters.get(path[6:])
        money = p is not None and p.type == "money"
    n = as_number(value)
    if money and n is not None:
        return f"${n:,.2f}"
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def render(template: str, card: cs.RuleCard, ctx: DealContext) -> str:
    def sub(m: re.Match[str]) -> str:
        path = m.group(1).strip()
        try:
            return _fmt(ctx.resolve(path), path, card)
        except ValueError:
            return m.group(0)

    return _PLACEHOLDER.sub(sub, template)


def _exposure(card: cs.RuleCard, ctx: DealContext) -> Decimal | None:
    v = ctx.resolve(card.exposure.path)
    n = None if v is ABSENT or v is MISSING else as_number(v)
    return n.quantize(Decimal("0.01")) if n is not None else None


def _plain(v: Any) -> Any:
    if v is ABSENT or v is MISSING:
        return None
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, dict):
        out = {k: _plain(x) for k, x in v.items() if k != "curve"}
        if "curve" in v:
            out["curve_points"] = len(v["curve"])
        return out
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _evaluate_card(card: cs.RuleCard, ctx: DealContext, facts: DealFacts) -> RuleResult:
    basis = facts.basis_date(card.applies_to.date_basis)
    ok, why = applies(card, facts)
    if not ok:
        return RuleResult(card.rule_key, "not_applicable", {"applies_to": why}, basis_date=basis)
    try:
        out: Outcome = evaluate(card.check, ctx)
    except Exception as exc:  # a broken card or unexpected data is recorded, never raised into the pipeline
        return RuleResult(card.rule_key, "error", {"error": f"{type(exc).__name__}: {exc}"}, basis_date=basis)
    evidence: dict[str, Any] = {"checks": out.evidence, "applies_to": why}
    if out.result is None:
        return RuleResult(card.rule_key, "insufficient_data", evidence, basis_date=basis)
    if out.result is False:
        return RuleResult(card.rule_key, "pass", evidence, basis_date=basis)
    shown: dict[str, Any] = {}
    for path in card.finding.evidence:
        v = ctx.resolve(path)
        if path.startswith("events."):
            shown[path] = [{"seq": e.seq, "type": e.type, "event_id": e.id} for e in v]
        else:
            shown[path] = _plain(v)
    evidence["shown"] = shown
    return RuleResult(
        card.rule_key, "fire", evidence,
        exposure_usd=_exposure(card, ctx),
        title=render(card.finding.title_template, card, ctx),
        explanation=render(card.finding.explanation_template, card, ctx),
        label=card.finding.label, severity=card.severity, basis_date=basis,
    )  # fmt: skip


def expectation_of(result: Result) -> str:
    """rule_tests.expected uses fire, no_fire and not_applicable."""
    return {"fire": "fire", "not_applicable": "not_applicable"}.get(result, "no_fire")


def evaluate_card(card: cs.RuleCard, ctx: DealContext, facts: DealFacts) -> RuleResult:
    """Evaluate one card in a custom span: rules.evaluate with rule key and result."""
    with span("rules.evaluate", rule_key=card.rule_key) as sp:
        result = _evaluate_card(card, ctx, facts)
        sp.set_attribute("result", result.result)
        return result
