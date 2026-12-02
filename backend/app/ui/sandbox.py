"""POST /sandbox/evaluate-versions: the frontend's Live deal sandbox sends its draft as UI deal versions; they are turned
into catalog events (price agreed and the first terms, then one event per change between versions), run through the
projector, the finance engine and every active rule in memory, and answered in the frontend's SandboxResult shape.
Nothing is stored."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse, ValidationFailed
from app.diff.semantic_diff import version_diff
from app.events import catalog
from app.events.projector import ProjectorEvent
from app.events.schemas import DealVersionOut
from app.finance.whatif import loan_figures
from app.review.views import evidence_items, frontend_type
from app.rules import card_schema as cs
from app.rules import deal_context
from app.rules.evaluator import evaluate_card, params_of, select_version
from app.rules.models import RuleVersion

router = APIRouter(tags=["sandbox"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
TYPE = {"GAP": "GAP", "VSC": "VSC", "TIRE_WHEEL": "TIRE_WHEEL", "PAINT_FABRIC": "APPEARANCE", "PREPAID_MAINT": "MAINTENANCE",
        "THEFT_ETCH": "THEFT"}  # fmt: skip
CODE = {v: k for k, v in TYPE.items()}


class UiVersions(BaseModel):
    versions: list[dict[str, Any]] = Field(min_length=1, max_length=20)
    events: list[dict[str, Any]] = Field(default=[], max_length=200)


def _s(v: Any) -> str:
    return str(Decimal(str(v)).quantize(Decimal("0.01")))


def _rate(v: Any) -> str:
    return str(Decimal(str(v)).quantize(Decimal("0.001")))


def _at(v: dict[str, Any], i: int, base: datetime) -> datetime:
    try:
        return datetime.fromisoformat(str(v["created_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return base + timedelta(minutes=10 * i)


def _product(p: dict[str, Any]) -> dict[str, Any]:
    ptype = TYPE.get(str(p.get("code")), str(p.get("code")))
    return {"product_id": f"P-SBX-{p.get('code')}", "product_type": ptype, "provider": str(p.get("provider_id") or "DriveCare"),
            "price": _s(p.get("price", 0)), "dealer_cost": None, "term_months": p.get("term_months") or None,
            "term_miles": p.get("max_miles") or None, "coverage": None,
            "consent": {"method": "e_signature", "captured_at": "2026-10-20T17:00:00Z"}}  # fmt: skip


def to_events(versions: list[dict[str, Any]], ui_events: list[dict[str, Any]]) -> list[ProjectorEvent]:
    base = datetime.fromisoformat("2026-10-20T17:00:00+00:00")
    v1 = versions[0]
    t0 = _at(v1, 0, base)
    raw: list[tuple[str, dict[str, Any], datetime]] = []

    def add(t: str, p: dict[str, Any], at: datetime) -> None:
        raw.append((t, p, at))

    price = _s(v1["vehicle_price"])
    add(
        "DEAL_CREATED",
        {"dealer_id": "sandbox", "deal_number": "DT-0000", "channel": "showroom", "salesperson_ref": "SP"},
        t0 - timedelta(minutes=30),
    )
    add("CUSTOMER_ATTACHED", {"customer_initials": "SB", "state_code": "CA"}, t0 - timedelta(minutes=29))
    add("VEHICLE_SELECTED", {"vin": "SYNSANDBOX0000001", "year": 2026, "make": "Toyota", "model": "RAV4", "trim": "XLE",
                             "condition": "new", "odometer": 12, "gvwr_lbs": 4400, "msrp": price, "book_value": price,
                             "manufacturer_warranty": {"months": 36, "miles": 36000, "in_service_date": t0.date().isoformat()},
                             "fuel_type": "gas", "has_catalytic_converter": True}, t0 - timedelta(minutes=28))  # fmt: skip
    add(
        "PRICE_QUOTED", {"vehicle_price": price, "fees": [], "total_price": price}, t0 - timedelta(minutes=20)
    )
    add(
        "PRICE_ACCEPTED",
        {"vehicle_price": price, "fees": [], "total_price": price, "acceptance_method": "signed_worksheet"},
        t0,
    )
    add("FINANCE_TERMS_PROPOSED", {"apr": _rate(v1["apr"]), "term_months": int(v1["term_months"]), "down_payment": _s(v1["down_payment"]),
                                   "lender_ref": "LND"}, t0 + timedelta(minutes=1))  # fmt: skip
    add("CREDIT_APP_SUBMITTED", {"lender_refs": ["LND"]}, t0 + timedelta(minutes=2))
    approved = next((e for e in ui_events if e.get("type") == "CREDIT_APPROVED"), None)
    add(
        "LENDER_DECISION",
        {"lender_ref": "LND", "decision": "approved", "buy_rate": _rate(v1["apr"]), "conditions": []},
        t0 + timedelta(minutes=3),
    )
    for d in ("total_price", "addon_not_required", "total_of_payments"):
        add(
            "DISCLOSURE_PRESENTED",
            {"disclosure_type": d, "version": "v1", "acknowledged": True},
            t0 + timedelta(minutes=4),
        )
    for p in v1.get("products", []):
        add("PRODUCT_ADDED", _product(p), t0 + timedelta(minutes=5))
    add("TERMS_ACCEPTED", {"total_price": price, "product_ids": [f"P-SBX-{p.get('code')}" for p in v1.get("products", [])],
                           "apr": _rate(v1["apr"]), "term_months": int(v1["term_months"]), "acceptance_method": "e_signature"},
        t0 + timedelta(minutes=6))  # fmt: skip
    _ = approved
    prev = v1
    for i, v in enumerate(versions[1:], start=1):
        at = max(_at(v, i, base), raw[-1][2] + timedelta(seconds=30))
        reason = v.get("reason") or None
        before = {p["code"]: p for p in prev.get("products", [])}
        after = {p["code"]: p for p in v.get("products", [])}
        for code, p in after.items():
            if code not in before:
                add("PRODUCT_ADDED", _product(p), at)
            elif Decimal(str(p["price"])) != Decimal(str(before[code]["price"])):
                add("PRODUCT_PRICE_CHANGED", {"product_id": f"P-SBX-{code}", "from": _s(before[code]["price"]), "to": _s(p["price"]),
                                              "reason_code": reason}, at)  # fmt: skip
        for code in before:
            if code not in after:
                add("PRODUCT_REMOVED", {"product_id": f"P-SBX-{code}", "reason_code": reason}, at)
        if Decimal(str(v["apr"])) != Decimal(str(prev["apr"])):
            add(
                "RATE_CHANGED", {"from": _rate(prev["apr"]), "to": _rate(v["apr"]), "reason_code": reason}, at
            )
        if int(v["term_months"]) != int(prev["term_months"]):
            add(
                "TERM_CHANGED",
                {"from": int(prev["term_months"]), "to": int(v["term_months"]), "reason_code": reason},
                at,
            )
        if Decimal(str(v["down_payment"])) != Decimal(str(prev["down_payment"])):
            add(
                "DOWN_PAYMENT_CHANGED",
                {"from": _s(prev["down_payment"]), "to": _s(v["down_payment"]), "reason_code": reason},
                at,
            )
        prev = v
    if any(e.get("type") == "CONTRACT_SIGNED" for e in ui_events):
        add(
            "CONTRACT_SIGNED",
            {"contract_date": raw[-1][2].date().isoformat(), "final_terms": None},
            raw[-1][2] + timedelta(minutes=1),
        )
    out = []
    for n, (t, p, at) in enumerate(sorted(raw, key=lambda r: r[2]), start=1):
        out.append(ProjectorEvent(n, t, catalog.normalise(t, p), at, f"sbx-{n}"))
    return out


@router.post("/sandbox/evaluate-versions", responses={c: {"model": ErrorResponse} for c in (401, 403, 422)})
async def evaluate_versions(body: UiVersions, user: Reader, db: TenantDb) -> dict[str, Any]:
    """The Live deal sandbox: findings from every active rule, the current loan figures and the last change's diff."""
    try:
        events = to_events(body.versions, body.events)
    except (KeyError, ValueError, catalog.ValidationError, catalog.UnknownEventType) as exc:
        raise ValidationFailed(f"The draft cannot be turned into deal events: {exc}") from exc
    if any(e.event_type == "CONTRACT_SIGNED" for e in events):  # the sandbox never knows the final terms
        events = [e for e in events if e.event_type != "CONTRACT_SIGNED"]
    ctx, facts = deal_context.build(events)
    findings = []
    by_rule: dict[Any, list[RuleVersion]] = {}
    for v in (
        await db.execute(select(RuleVersion).where(RuleVersion.status.in_(("active", "superseded"))))
    ).scalars():
        by_rule.setdefault(v.rule_id, []).append(v)
    day = events[-1].occurred_at.date()
    version_of = {e.seq: (ctx.state_at(e.seq) or {}).get("version_no", 0) for e in events}
    for versions in by_rule.values():
        if not any(v.status == "active" for v in versions):
            continue
        versions.sort(key=lambda v: v.effective_from)
        chosen = select_version(
            versions,
            facts.basis_date(cs.RuleCard.model_validate(versions[-1].definition).applies_to.date_basis)
            or day,
        )
        if chosen is None:
            continue
        card = cs.RuleCard.model_validate(chosen.definition)
        ctx.params = params_of(card)
        r = evaluate_card(card, ctx, facts)
        if r.result != "fire":
            continue
        seqs = [
            s
            for c in r.evidence.get("checks", [])
            if c.get("result") is True
            for s in [c.get("seq")]
            if isinstance(s, int)
        ]
        v_to = int(ctx.state.get("version_no", 1))
        findings.append({
            "type": frontend_type(card.rule_key), "title": r.title or card.title, "severity": card.severity,
            "version_from": min((version_of.get(s, v_to) for s in seqs), default=v_to) or 1, "version_to": v_to,
            "rule_id": card.rule_key, "evidence": [e.model_dump() for e in evidence_items(r.evidence)],
            "uncertainty": 0.0 if not cs.uses_benefit(card.check) else 0.2,
            "refund_exposure": float(r.exposure_usd or 0), "customer_exposure": float(r.exposure_usd or 0),
            "product_codes": [CODE.get(p["product_type"], p["product_type"]) for p in ctx.state.get("products", {}).values()
                              if f"products[{p['product_type']}]" in str(card.inputs)],
            "lane": "policy" if card.is_policy else "law", "label": card.finding.label,
        })  # fmt: skip
    last = body.versions[-1]
    current = loan_figures(
        Decimal(str(last["amount_financed"])), Decimal(str(last["apr"])), int(last["term_months"])
    )
    diff = None
    if len(body.versions) > 1:
        a, b = (DealVersionOut.model_validate({**v, "products": [{**p, "name": p.get("name") or p["code"], "provider_id": p.get("provider_id", "")}
                                                                 for p in v.get("products", [])]}) for v in body.versions[-2:])  # fmt: skip
        diff = version_diff(a, b)
    return {
        "findings": findings,
        "current": {k: float(v) if isinstance(v, Decimal) else v for k, v in current.items()},
        "diff": diff,
    }
