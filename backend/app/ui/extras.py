"""GET /lenders, GET /rules/{id} and POST /rules/{id}/impact-check, for the frontend once its mocks are gone (phase 11).

The impact check answers "what if this rule changed" from the rule's latest impact replay (rule_impact_results, one row
per stored deal): moving the effective date and disabling the rule are exact counts over the replayed deals; a threshold
change has no replay of its own, so it scales the in-effect result (a 10% stricter threshold flags about 7.5% more
deals) and says so with basis "estimate". Nothing is stored."""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse, NotFound
from app.events.models import Deal, DealCurrent
from app.events.schemas import DealOut, MoneyNum
from app.events.service import deals_out
from app.review.models import Finding
from app.review.schemas import RuleOut
from app.review.views import rule_out
from app.rules.api import _current_versions, _rule, _settings
from app.rules.evaluator import PT
from app.rules.models import RuleImpactResult, RuleValidationRun
from app.tenancy.models import Dealer

router = APIRouter(tags=["ui"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}
LENDERS = Path(__file__).resolve().parents[2] / "data" / "reference" / "lenders.csv"
CENT = Decimal("0.01")


class LenderOut(BaseModel):
    id: str
    name: str


class ImpactChange(BaseModel):
    type: Literal["effective_date", "threshold", "disable"]
    effective_date: date | None = None
    threshold_pct: float | None = Field(default=None, ge=-50, le=50)

    @model_validator(mode="after")
    def _needs_value(self) -> Self:
        if self.type == "effective_date" and self.effective_date is None:
            raise ValueError("Choose a valid effective date.")
        if self.type == "threshold" and self.threshold_pct is None:
            raise ValueError("Enter how much the threshold changes, in percent.")
        return self


class ImpactRooftop(BaseModel):
    dealer_id: str
    dealer_name: str
    deals: int
    refund_exposure: MoneyNum


class ImpactSampleDeal(BaseModel):
    deal_id: str
    customer_display: str
    dealer_id: str
    dealer_name: str
    vehicle_label: str
    status: str
    risk_score: float
    refund_exposure: MoneyNum
    findings_citing_rule: int


class ImpactResult(BaseModel):
    rule_id: str
    change: ImpactChange
    change_summary: str
    latest_change: str
    affected_deals: int
    affected_dealers: int
    estimated_refund_exposure: MoneyNum
    by_rooftop: list[ImpactRooftop]
    sample_deals: list[ImpactSampleDeal]
    scanned_deals: int = Field(description="Deals in the impact replay the result is drawn from")
    basis: Literal["replay", "estimate"]
    run_finished_at: str | None


@cache
def _lenders() -> list[LenderOut]:
    with LENDERS.open(newline="", encoding="utf-8") as f:
        return [LenderOut(id=r["lender_ref"], name=r["name"]) for r in csv.DictReader(f)]


@router.get("/lenders", response_model=list[LenderOut], responses=RESP)
async def list_lenders(user: Reader) -> list[LenderOut]:
    """The lenders from the reference data (Pacific Crest Credit Union, Summit Auto Finance, Golden Bay Bank)."""
    return _lenders()


@router.get("/rules/{rule_id}", response_model=RuleOut, tags=["rules"], responses=RESP)
async def get_rule(rule_id: str, user: Reader, db: TenantDb) -> RuleOut:
    """One rule with its current version and whether it runs for your dealer group."""
    rule = await _rule(db, rule_id)
    v = (await _current_versions(db)).get(rule.id)
    if v is None:
        raise NotFound(f"Rule {rule_id} has no version.")
    return rule_out(rule, v, (await _settings(db, user.dealer_group_id)).get(rule.id, True))


def allocate(total: int, weights: list[int]) -> list[int]:
    """Largest-remainder split of a whole number in proportion to weights; the parts add up to total."""
    s = sum(weights)
    if total <= 0 or s <= 0:
        return [0 for _ in weights]
    exact = [total * w / s for w in weights]
    out = [int(x) for x in exact]
    order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - out[i]), i))
    for i in order[: total - sum(out)]:
        out[i] += 1
    return out


def _exposure(r: RuleImpactResult) -> Decimal:
    return Decimal(str((r.evidence or {}).get("exposure", "0")))


def _summary(change: ImpactChange) -> str:
    if change.type == "effective_date":
        return f"Effective date moved to {change.effective_date}."
    if change.type == "threshold":
        pct = change.threshold_pct or 0
        return f"Threshold made {abs(pct):g}% {'stricter' if pct > 0 else 'looser'} (estimate)."
    return "Rule disabled: it stops flagging deals until it is enabled again."


@router.post("/rules/{rule_id}/impact-check", response_model=ImpactResult, tags=["rules"], responses=RESP)
async def impact_check(rule_id: str, change: ImpactChange, user: Reader, db: TenantDb) -> ImpactResult:
    """What a change to the rule would touch: deals, rooftops and refund exposure, from its latest impact replay."""
    rule = await _rule(db, rule_id)
    v = (await _current_versions(db)).get(rule.id)
    if v is None:
        raise NotFound(f"Rule {rule_id} has no version.")
    run = (await db.execute(select(RuleValidationRun).where(RuleValidationRun.rule_version_id == v.id,
                                                            RuleValidationRun.kind == "impact_replay")
                            .order_by(RuleValidationRun.finished_at.desc().nulls_last()).limit(1))).scalars().first()  # fmt: skip
    rows = (
        []
        if run is None
        else list(
            (await db.execute(select(RuleImpactResult).where(RuleImpactResult.run_id == run.id))).scalars()
        )
    )
    fire = [r for r in rows if r.result == "fire"]
    pairs = [] if not fire else list((await db.execute(select(DealCurrent, Deal).join(Deal, Deal.id == DealCurrent.deal_id)
                                                       .where(Deal.id.in_([r.deal_id for r in fire])))).tuples().all())  # fmt: skip
    scope = user.dealer_scope(Action.READ)
    pairs = [(c, d) for c, d in pairs if scope is None or d.dealer_id in scope]
    outs = await deals_out(db, pairs) if pairs else []
    deal_of: dict[Any, DealOut] = {d.id: o for (_, d), o in zip(pairs, outs, strict=True)}
    fire = [r for r in fire if r.deal_id in deal_of]
    names = {str(d.id): d.name for d in (await db.execute(select(Dealer))).scalars()}

    def basis_date(r: RuleImpactResult) -> date:
        raw = (r.evidence or {}).get("basis_date")
        return date.fromisoformat(raw) if raw else deal_of[r.deal_id].deal_date.astimezone(PT).date()

    in_effect = [r for r in fire if r.in_effect_on_deal_date]
    share = 1.0
    if change.type == "effective_date":
        start, end = change.effective_date, v.effective_to
        assert start is not None  # checked by ImpactChange
        selected = [r for r in fire if basis_date(r) >= start and (end is None or basis_date(r) < end)]
    elif change.type == "disable":
        selected = in_effect
    else:
        selected = in_effect
        share = max(0.0, 1 + max(-50.0, min(50.0, change.threshold_pct or 0)) / 100 * 0.75)

    groups: dict[str, list[RuleImpactResult]] = defaultdict(list)
    for r in selected:
        groups[deal_of[r.deal_id].dealer_id].append(r)
    dealer_ids = sorted(groups, key=lambda k: (-len(groups[k]), names.get(k, k)))
    counts = [len(groups[k]) for k in dealer_ids]
    deals = counts if share == 1.0 else allocate(round(len(selected) * share), counts)
    rooftops = []
    for k, n in zip(dealer_ids, deals, strict=True):
        exp = sum((_exposure(r) for r in groups[k]), Decimal("0"))
        if share != 1.0:
            exp = (exp * Decimal(str(share))).quantize(CENT)
        if n > 0:
            rooftops.append(
                ImpactRooftop(dealer_id=k, dealer_name=names.get(k, k), deals=n, refund_exposure=exp)
            )

    top = sorted(
        selected, key=lambda r: (-_exposure(r), -deal_of[r.deal_id].risk_score, deal_of[r.deal_id].id)
    )[:6]
    cites: Counter[Any] = Counter()
    if top:
        q = (select(Finding.deal_id, func.count()).where(Finding.rule_id == rule.id, Finding.deal_id.in_([r.deal_id for r in top]))
             .group_by(Finding.deal_id))  # fmt: skip
        cites.update({d: int(n) for d, n in (await db.execute(q)).tuples()})
    samples = []
    for r in top:
        o = deal_of[r.deal_id]
        label = " ".join(
            str(x) for x in (o.vehicle.year, o.vehicle.make, o.vehicle.model, o.vehicle.trim) if x
        )
        samples.append(ImpactSampleDeal(deal_id=o.id, customer_display=o.customer_display, dealer_id=o.dealer_id,
                                        dealer_name=names.get(o.dealer_id, o.dealer_id), vehicle_label=label, status=o.status,
                                        risk_score=o.risk_score, refund_exposure=o.refund_exposure,
                                        findings_citing_rule=cites.get(r.deal_id, 0)))  # fmt: skip
    return ImpactResult(
        rule_id=rule.rule_key, change=change, change_summary=_summary(change),
        latest_change=f"v{v.version_no} ({v.status}), effective {v.effective_from.isoformat()}",
        affected_deals=sum(x.deals for x in rooftops), affected_dealers=len(rooftops),
        estimated_refund_exposure=sum((x.refund_exposure for x in rooftops), Decimal("0")),
        by_rooftop=rooftops, sample_deals=samples, scanned_deals=len(rows),
        basis="replay" if share == 1.0 else "estimate",
        run_finished_at=run.finished_at.isoformat() if run and run.finished_at else None,
    )  # fmt: skip
