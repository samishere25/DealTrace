"""GET /rules, PATCH /rules/{id}, GET /rules/{id}/blast-radius and POST /sandbox/evaluate (spec 13.1).

Rules are global; whether one runs for a dealer group is dealer_group_rule_settings (pausing is audited and needs a
reason). The blast radius reads the latest impact replay of the rule's current version for the caller's dealer
group. The sandbox runs catalog events through the projector, the finance engine and every active rule in memory;
nothing is stored.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit
from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse, NotFound, ValidationFailed
from app.events import catalog
from app.events.models import Deal
from app.events.projector import ProjectorEvent
from app.events.schemas import MoneyNum
from app.review.schemas import RuleOut
from app.review.views import frontend_type, rule_out
from app.rules import card_schema as cs
from app.rules import deal_context
from app.rules.evaluator import evaluate_card, params_of, select_version
from app.rules.models import Rule, RuleImpactResult, RuleValidationRun, RuleVersion

router = APIRouter()
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
Pauser = Annotated[CurrentUser, Depends(require(Action.PAUSE_RULE))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}


class RulePage(BaseModel):
    items: list[RuleOut]
    total: int
    page: int
    page_size: int


class RulePatch(BaseModel):
    enabled: bool
    reason: str = Field(min_length=3, max_length=500)


class BlastRadiusOut(BaseModel):
    rule_id: str
    change_description: str
    affected_deals: int
    affected_dealers: int
    estimated_refund_exposure: MoneyNum
    sample_deal_ids: list[str]
    run_finished_at: datetime | None


class SandboxEvent(BaseModel):
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime


class SandboxIn(BaseModel):
    events: list[SandboxEvent] = Field(min_length=1, max_length=200)
    dealer_state: str = "CA"


class SandboxFinding(BaseModel):
    rule_key: str
    type: str
    title: str | None
    explanation: str | None
    severity: str
    lane: Literal["law", "policy"]
    label: str
    exposure_usd: MoneyNum | None
    evidence: dict[str, Any]


class SandboxOut(BaseModel):
    findings: list[SandboxFinding]
    results: dict[str, str] = Field(
        description="rule key -> fire, pass, not_applicable, insufficient_data or error"
    )
    computed: dict[str, str | None]
    version_no: int


async def _current_versions(session: AsyncSession) -> dict[UUID, RuleVersion]:
    """The active version of each rule, or its latest version when none is active."""
    out: dict[UUID, RuleVersion] = {}
    for v in (
        await session.execute(select(RuleVersion).order_by(RuleVersion.rule_id, RuleVersion.version_no))
    ).scalars():
        prev = out.get(v.rule_id)
        if prev is None or prev.status != "active":
            out[v.rule_id] = v
    return out


async def _settings(session: AsyncSession, group_id: UUID | None) -> dict[UUID, bool]:
    if group_id is None:
        return {}
    rows = await session.execute(text("SELECT rule_id, enabled FROM dealer_group_rule_settings WHERE dealer_group_id = :g"),
                                 {"g": str(group_id)})  # fmt: skip
    return {r[0]: bool(r[1]) for r in rows}


async def _rule(session: AsyncSession, rule_key: str) -> Rule:
    rule = (await session.execute(select(Rule).where(Rule.rule_key == rule_key))).scalars().first()
    if rule is None:
        raise NotFound(f"Rule {rule_key} was not found.")
    return rule


@router.get("/rules", response_model=RulePage, tags=["rules"], responses=RESP)
async def list_rules(
    user: Reader, db: TenantDb, status: Literal["Active", "Draft"] | None = None, jurisdiction: str | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> RulePage:  # fmt: skip
    """Every rule with its current version, effective dates, lane and whether it runs for your dealer group."""
    versions = await _current_versions(db)
    enabled = await _settings(db, user.dealer_group_id)
    items = []
    for rule in (await db.execute(select(Rule).order_by(Rule.rule_key))).scalars():
        v = versions.get(rule.id)
        if v is None:
            continue
        out = rule_out(rule, v, enabled.get(rule.id, True))
        if status and out.status != status:
            continue
        if jurisdiction and jurisdiction.lower() not in (out.jurisdiction.lower(), rule.jurisdiction.lower()):
            continue
        if q and q.lower() not in f"{rule.rule_key} {rule.title}".lower():
            continue
        items.append(out)
    start = (page - 1) * page_size
    return RulePage(items=items[start : start + page_size], total=len(items), page=page, page_size=page_size)


@router.patch("/rules/{rule_id}", response_model=RuleOut, tags=["rules"], responses=RESP)
async def patch_rule(rule_id: str, body: RulePatch, user: Pauser, db: TenantDb) -> RuleOut:
    """Pause or resume a rule for your dealer group only. The reason is required and audited."""
    if user.dealer_group_id is None:
        raise ValidationFailed("Pausing a rule needs a user that belongs to a dealer group.")
    rule = await _rule(db, rule_id)
    before = (await _settings(db, user.dealer_group_id)).get(rule.id, True)
    await db.execute(text(
        "INSERT INTO dealer_group_rule_settings (dealer_group_id, rule_id, enabled, reason, changed_by, changed_at) "
        "VALUES (:g, :r, :e, :why, :u, now()) ON CONFLICT (dealer_group_id, rule_id) DO UPDATE "
        "SET enabled = EXCLUDED.enabled, reason = EXCLUDED.reason, changed_by = EXCLUDED.changed_by, changed_at = now()"),
        {"g": str(user.dealer_group_id), "r": str(rule.id), "e": body.enabled, "why": body.reason.strip(), "u": str(user.id)})  # fmt: skip
    await audit.append(db, audit.AuditEntry(
        action="Rule resumed" if body.enabled else "Rule paused", actor_type="user", actor_id=str(user.id),
        dealer_group_id=user.dealer_group_id, entity_type="rule", entity_id=rule.id,
        before={"enabled": before}, after={"enabled": body.enabled, "reason": body.reason.strip()}))  # fmt: skip
    v = (await _current_versions(db))[rule.id]
    return rule_out(rule, v, body.enabled)


@router.get("/rules/{rule_id}/blast-radius", response_model=BlastRadiusOut, tags=["rules"], responses=RESP)
async def blast_radius(rule_id: str, user: Reader, db: TenantDb) -> BlastRadiusOut:
    """Deals the rule's current version fires on (in effect on the deal date), from its latest impact replay."""
    rule = await _rule(db, rule_id)
    v = (await _current_versions(db)).get(rule.id)
    if v is None:
        raise NotFound(f"Rule {rule_id} has no version.")
    run = (await db.execute(select(RuleValidationRun).where(RuleValidationRun.rule_version_id == v.id,
                                                            RuleValidationRun.kind == "impact_replay")
                            .order_by(RuleValidationRun.finished_at.desc().nulls_last()).limit(1))).scalars().first()  # fmt: skip
    rows = [] if run is None else (await db.execute(select(RuleImpactResult).where(
        RuleImpactResult.run_id == run.id, RuleImpactResult.result == "fire",
        RuleImpactResult.in_effect_on_deal_date.is_(True)))).scalars().all()  # fmt: skip
    deals = {
        d.id: d
        for d in (await db.execute(select(Deal).where(Deal.id.in_([r.deal_id for r in rows])))).scalars()
    }
    exposure = sum((Decimal(str((r.evidence or {}).get("exposure", "0"))) for r in rows), Decimal("0"))
    ranked = sorted(rows, key=lambda r: Decimal(str((r.evidence or {}).get("exposure", "0"))), reverse=True)
    return BlastRadiusOut(
        rule_id=rule.rule_key, change_description=f"v{v.version_no} ({v.status}), effective {v.effective_from.isoformat()}",
        affected_deals=len(rows), affected_dealers=len({deals[r.deal_id].dealer_id for r in rows if r.deal_id in deals}),
        estimated_refund_exposure=exposure, sample_deal_ids=[deals[r.deal_id].deal_number for r in ranked[:4] if r.deal_id in deals],
        run_finished_at=run.finished_at if run else None,
    )  # fmt: skip


@router.post("/sandbox/evaluate", response_model=SandboxOut, tags=["sandbox"], responses=RESP)
async def sandbox_evaluate(body: SandboxIn, user: Reader, db: TenantDb) -> SandboxOut:
    """Catalog events (as POST /ingest/events takes them) through the projector, finance engine and every active rule,
    in memory. Nothing is stored."""
    try:
        events = [ProjectorEvent(i, e.event_type, catalog.normalise(e.event_type, e.payload), e.occurred_at, f"sandbox-{i}")
                  for i, e in enumerate(sorted(body.events, key=lambda x: x.occurred_at), start=1)]  # fmt: skip
    except (catalog.UnknownEventType, catalog.ValidationError) as exc:
        raise ValidationFailed(f"Event rejected by the catalog: {exc}") from exc
    ctx, facts = deal_context.build(events, dealer_state=body.dealer_state)
    by_rule: dict[UUID, list[RuleVersion]] = {}
    for v in (
        await db.execute(select(RuleVersion).where(RuleVersion.status.in_(("active", "superseded"))))
    ).scalars():
        by_rule.setdefault(v.rule_id, []).append(v)
    enabled = await _settings(db, user.dealer_group_id)
    findings, results = [], {}
    basis_default = events[-1].occurred_at.date()
    for rule_id, versions in by_rule.items():
        if not enabled.get(rule_id, True) or not any(v.status == "active" for v in versions):
            continue
        versions.sort(key=lambda v: v.effective_from)
        probe = cs.RuleCard.model_validate(versions[-1].definition)
        chosen = select_version(versions, facts.basis_date(probe.applies_to.date_basis) or basis_default)
        if chosen is None:
            continue
        card = cs.RuleCard.model_validate(chosen.definition)
        ctx.params = params_of(card)
        r = evaluate_card(card, ctx, facts)
        results[card.rule_key] = r.result
        if r.result == "fire":
            findings.append(SandboxFinding(rule_key=card.rule_key, type=frontend_type(card.rule_key), title=r.title,
                                           explanation=r.explanation, severity=card.severity,
                                           lane="policy" if card.is_policy else "law", label=card.finding.label,
                                           exposure_usd=r.exposure_usd, evidence=r.evidence))  # fmt: skip
    return SandboxOut(
        findings=findings,
        results=results,
        computed=dict(ctx.computed),
        version_no=int(ctx.state.get("version_no", 0)),
    )
