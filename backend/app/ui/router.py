"""Endpoints the frontend needs once its mocks are gone (phase 11 switch-over): GET /users, GET /providers,
POST /findings/assign, GET /activity, GET /deals/{id}/activity, GET /audit-log/facets, GET /search and the saved what-if
branches (GET/POST /deals/{id}/branches, DELETE /branches/{id}). Shapes match frontend/src/types."""

from __future__ import annotations

import csv
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit
from app.audit.models import AuditLog
from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.models import User
from app.auth.permissions import Action
from app.auth.repository import grants_for
from app.auth.schemas import initials_of, main_role
from app.core.db import new_id
from app.core.errors import ErrorResponse, Forbidden, NotFound, ValidationFailed
from app.events.models import Deal
from app.events.service import visible_deal
from app.review.models import Finding
from app.review.schemas import AuditEventOut, FindingOut
from app.review.views import audit_out, finding_out
from app.rules.models import Rule
from app.tenancy.models import Dealer
from app.ui.refs import audit_item, public_refs

router = APIRouter(tags=["ui"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
Decider = Annotated[CurrentUser, Depends(require(Action.DECIDE_FINDING))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}
CATALOG = Path(__file__).resolve().parents[2] / "data" / "reference" / "product_catalog.csv"
FRONTEND_CODE = {"VSC": "VSC", "GAP": "GAP", "TIRE_WHEEL": "TIRE_WHEEL", "PAINT_FABRIC": "PAINT_FABRIC",
                 "PREPAID_MAINT": "PREPAID_MAINT", "THEFT_ETCH": "THEFT_ETCH"}  # fmt: skip


class UserOut(BaseModel):
    id: str
    name: str
    role: str
    email: str
    initials: str


class ProviderOut(BaseModel):
    id: str
    name: str
    product_codes: list[str]


class AssignIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=200)
    assignee_id: UUID


class AssignOut(BaseModel):
    updated: list[FindingOut]
    audit_events: list[AuditEventOut]


class ActivityItem(BaseModel):
    id: str
    timestamp: datetime
    actor_id: str
    actor_name: str
    kind: Literal["finding", "decision", "deal", "rule", "report"]
    text: str
    href: str | None


class AuditItem(AuditEventOut):
    actor_name: str


class AuditFacets(BaseModel):
    actors: list[dict[str, str]]
    actions: list[str]


class SearchResult(BaseModel):
    kind: Literal["deal", "finding", "rule", "dealer"]
    id: str
    title: str
    subtitle: str
    href: str


class WhatIfParams(BaseModel):
    removeProducts: list[str] | None = None
    termMonths: int | None = Field(default=None, gt=0, le=120)
    apr: float | None = Field(default=None, ge=0, le=36)


class BranchIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_version: int = Field(ge=1)
    params: WhatIfParams


class BranchOut(BaseModel):
    id: str
    deal_id: str
    name: str
    base_version: int
    params: dict[str, Any]
    created_at: datetime
    created_by: str


async def _users(db: AsyncSession, group_id: UUID | None) -> dict[UUID, UserOut]:
    rows = (await db.execute(select(User).where(User.dealer_group_id == group_id))).scalars().all()
    out = {}
    for u in rows:
        roles = {r for r, _ in await grants_for(db, u.id)}
        out[u.id] = UserOut(
            id=str(u.id),
            name=u.display_name,
            role=main_role(roles),
            email=u.email,
            initials=initials_of(u.display_name),
        )
    return out


@router.get("/users", response_model=list[UserOut], responses=RESP)
async def list_users(user: Reader, db: TenantDb) -> list[UserOut]:
    """People in your dealer group (assignees, actors in the audit log)."""
    return sorted((await _users(db, user.dealer_group_id)).values(), key=lambda u: u.name)


@cache
def _providers() -> list[ProviderOut]:
    by: dict[str, list[str]] = {}
    with CATALOG.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for name in [r["provider"], *(x for x in (r.get("alt_providers") or "").split("|") if x)]:
                by.setdefault(name, []).append(FRONTEND_CODE.get(r["product_code"], r["product_code"]))
    return [
        ProviderOut(id=name.lower().replace(" ", "-"), name=name, product_codes=codes)
        for name, codes in sorted(by.items())
    ]


@router.get("/providers", response_model=list[ProviderOut], responses=RESP)
async def list_providers(user: Reader) -> list[ProviderOut]:
    """Product providers from the reference product catalog."""
    return _providers()


@router.post("/findings/assign", response_model=AssignOut, responses=RESP)
async def assign(body: AssignIn, user: Decider, db: TenantDb) -> AssignOut:
    """Bulk assign findings to a person in your group; one audit row per finding that changes hands."""
    people = await _users(db, user.dealer_group_id)
    if body.assignee_id not in people:
        raise ValidationFailed("The assignee is not in your dealer group.")
    rows = (
        (
            await db.execute(
                select(Finding, Deal)
                .join(Deal, Deal.id == Finding.deal_id)
                .where(Finding.public_id.in_(body.ids))
            )
        )
        .tuples()
        .all()
    )
    if len(rows) != len(set(body.ids)):
        raise NotFound("Some findings were not found.")
    updated, events = [], []
    for f, d in rows:
        if not user.can(Action.DECIDE_FINDING, d.dealer_id):
            raise Forbidden(f"You cannot assign {f.public_id}.")
        if f.assigned_to != body.assignee_id:
            before = str(f.assigned_to) if f.assigned_to else None
            f.assigned_to = body.assignee_id
            row = await audit.append(db, audit.AuditEntry(action="Finding assigned", actor_type="user", actor_id=str(user.id),
                                                           dealer_group_id=f.dealer_group_id, entity_type="finding", entity_id=f.id,
                                                           before={"assigned_to": before}, after={"assigned_to": str(body.assignee_id)}))  # fmt: skip
            events.append(audit_out(row))
        updated.append(finding_out(f, d.deal_number, f.exposure_usd or 0))  # type: ignore[arg-type]
    return AssignOut(updated=updated, audit_events=events)


# Deal-level audit actions as sentences; "{deal}" is the deal number.
DEAL_ACTIONS = {
    "PRECHECK_RUN": "ran the pre-sign check on {deal}",
    "PRECHECK_RESOLVED": "cleared the pre-sign check on {deal}",
    "PRECHECK_OVERRIDDEN": "overrode the pre-sign check on {deal}",
    "AGENT_PRECHECK": "had a plan for {deal} checked by the agent guardrail",
    "EVIDENCE_PACK_EXPORTED": "exported the evidence pack for {deal}",
    "DEAL_REPORT_EXPORTED": "exported a deal report for {deal}",
    "CUSTOMER_LINK_CREATED": "created a customer link for {deal}",
    "CUSTOMER_LINK_REVOKED": "turned off a customer link for {deal}",
}


def _deal_number(r: AuditLog, numbers: dict[UUID, str]) -> str | None:
    if r.entity_type == "deal" and r.entity_id in numbers:
        return numbers[r.entity_id]
    after = r.after if isinstance(r.after, dict) else {}
    number = after.get("deal_number")
    return number if isinstance(number, str) else None


async def _activity(db: AsyncSession, user: CurrentUser, rows: list[AuditLog]) -> list[ActivityItem]:
    people = await _users(db, user.dealer_group_id)
    ids = [r.entity_id for r in rows if r.entity_type == "finding" and r.entity_id]
    public = (
        {f.id: f.public_id for f in (await db.execute(select(Finding).where(Finding.id.in_(ids)))).scalars()}
        if ids
        else {}
    )
    deal_ids = [r.entity_id for r in rows if r.entity_type == "deal" and r.entity_id]
    numbers = (
        {d.id: d.deal_number for d in (await db.execute(select(Deal).where(Deal.id.in_(deal_ids)))).scalars()}
        if deal_ids
        else {}
    )
    out = []
    for r in rows:
        actor = people.get(UUID(r.actor_id)) if r.actor_id and len(r.actor_id) == 36 else None
        name = actor.name if actor else ("AI agent" if r.actor_type == "ai" else "DealTrace")
        pid = public.get(r.entity_id) if r.entity_id else None
        deal = _deal_number(r, numbers)
        if r.action.startswith("Decision recorded"):
            kind, text, href = (
                "decision",
                f"marked {pid} {r.action.split(': ', 1)[-1].replace('_', ' ')}",
                f"/findings/{pid}",
            )
        elif r.action in ("FINDING_OPENED", "FINDING_AUTO_RESOLVED", "Finding assigned"):
            verb = {
                "FINDING_OPENED": "opened",
                "FINDING_AUTO_RESOLVED": "auto-resolved",
                "Finding assigned": "assigned",
            }[r.action]
            kind, text, href = "finding", f"{verb} {pid}", f"/findings/{pid}"
        elif r.action in DEAL_ACTIONS and deal:
            kind, text, href = "deal", DEAL_ACTIONS[r.action].format(deal=deal), f"/deals/{deal}"
        elif r.action == "Conversation checked":
            text = f"checked an F&I conversation for {deal}" if deal else "checked an F&I conversation"
            kind, href = "deal", "/tools/conversation"
        elif r.entity_type in ("rule", "rule_version"):
            kind, text, href = "rule", r.action.replace("_", " ").lower(), "/rules"
        else:
            kind, text, href = "report", r.action.replace("_", " ").lower(), None
        out.append(
            ActivityItem(
                id=str(r.id),
                timestamp=r.at,
                actor_id=r.actor_id or r.actor_type,
                actor_name=name,
                kind=kind,
                text=text,
                href=href,
            )
        )
    return out


@router.get("/activity", response_model=list[ActivityItem], responses=RESP)
async def activity(
    user: Reader, db: TenantDb, limit: Annotated[int, Query(ge=1, le=100)] = 10, dealer_id: UUID | None = None
) -> list[ActivityItem]:
    """The latest audit events as sentences (sign-ins and role grants are left out; they stay in the audit log).
    With dealer_id only events about that rooftop's deals and findings."""
    q = select(AuditLog).where(AuditLog.entity_type.is_distinct_from("user")).order_by(AuditLog.at.desc())
    if dealer_id is None:
        return await _activity(db, user, list((await db.execute(q.limit(limit))).scalars()))
    rows = list((await db.execute(q.limit(500))).scalars())
    fids = [r.entity_id for r in rows if r.entity_type == "finding" and r.entity_id]
    dids = [r.entity_id for r in rows if r.entity_type == "deal" and r.entity_id]
    dealer_of: dict[UUID, UUID] = {}
    if fids:
        dealer_of.update((await db.execute(select(Finding.id, Deal.dealer_id).join(Deal, Deal.id == Finding.deal_id)
                                           .where(Finding.id.in_(fids)))).tuples().all())  # fmt: skip
    if dids:
        dealer_of.update(
            (await db.execute(select(Deal.id, Deal.dealer_id).where(Deal.id.in_(dids)))).tuples().all()
        )
    mine = [r for r in rows if r.entity_id is not None and dealer_of.get(r.entity_id) == dealer_id][:limit]
    return await _activity(db, user, mine)


@router.get("/deals/{deal_id}/activity", response_model=list[AuditItem], responses=RESP)
async def deal_activity(deal_id: str, user: Reader, db: TenantDb) -> list[AuditItem]:
    """Audit events about the deal and its findings, newest first, with the hash that links each into the chain."""
    _, deal = await visible_deal(db, user, deal_id)
    finding_ids = [
        f.id for f in (await db.execute(select(Finding).where(Finding.deal_id == deal.id))).scalars()
    ]
    rows = (await db.execute(select(AuditLog).where(or_(AuditLog.entity_id == deal.id, AuditLog.entity_id.in_(finding_ids)))
                             .order_by(AuditLog.at.desc()).limit(100))).scalars().all()  # fmt: skip
    people = await _users(db, user.dealer_group_id)
    refs = await public_refs(db, rows)
    out = []
    for r in rows:
        actor = people.get(UUID(r.actor_id)) if r.actor_id and len(r.actor_id) == 36 else None
        out.append(
            AuditItem(**audit_item(r, refs).model_dump(), actor_name=actor.name if actor else "DealTrace")
        )
    return out


@router.get("/audit-log/facets", response_model=AuditFacets, responses=RESP)
async def audit_facets(
    user: Annotated[CurrentUser, Depends(require(Action.READ_AUDIT))], db: TenantDb
) -> AuditFacets:
    people = await _users(db, user.dealer_group_id)
    actions = sorted(
        {a.split(":")[0] for a in (await db.execute(select(AuditLog.action).distinct())).scalars()}
    )
    return AuditFacets(actors=[{"id": u.id, "name": u.name} for u in people.values()], actions=actions)


@router.get("/search", response_model=list[SearchResult], responses=RESP)
async def search(
    user: Reader, db: TenantDb, q: Annotated[str, Query(min_length=1, max_length=100)]
) -> list[SearchResult]:
    like = f"%{q.strip()}%"
    out: list[SearchResult] = []
    scope = user.dealer_scope(Action.READ)
    dq = select(Deal).where(or_(Deal.deal_number.ilike(like), Deal.customer_initials.ilike(like))).limit(8)
    if scope is not None:
        dq = dq.where(Deal.dealer_id.in_(scope))
    out += [SearchResult(kind="deal", id=d.deal_number, title=d.deal_number, subtitle=d.customer_initials or "",
                         href=f"/deals/{d.deal_number}") for d in (await db.execute(dq)).scalars()]  # fmt: skip
    fq = select(Finding).where(or_(Finding.public_id.ilike(like), Finding.title.ilike(like))).limit(8)
    out += [SearchResult(kind="finding", id=f.public_id, title=f"{f.public_id} {f.title}", subtitle=f.label,
                         href=f"/findings/{f.public_id}") for f in (await db.execute(fq)).scalars()]  # fmt: skip
    rq = select(Rule).where(or_(Rule.rule_key.ilike(like), Rule.title.ilike(like))).limit(8)
    out += [SearchResult(kind="rule", id=r.rule_key, title=r.title, subtitle=r.rule_key, href=f"/rules/{r.rule_key}/blast-radius")
            for r in (await db.execute(rq)).scalars()]  # fmt: skip
    out += [SearchResult(kind="dealer", id=str(d.id), title=d.name, subtitle=f"{d.city}, {d.state_code}" if d.city else "", href=f"/deals?dealer={d.id}")
            for d in (await db.execute(select(Dealer).where(Dealer.name.ilike(like)).limit(5))).scalars()]  # fmt: skip
    return out


def _branch_out(row: Any, deal_number: str) -> BranchOut:
    return BranchOut(id=str(row.id), deal_id=deal_number, name=row.name, base_version=row.base_version, params=row.params,
                     created_at=row.created_at, created_by=str(row.created_by))  # fmt: skip


@router.get("/deals/{deal_id}/branches", response_model=list[BranchOut], responses=RESP)
async def list_branches(deal_id: str, user: Reader, db: TenantDb) -> list[BranchOut]:
    from sqlalchemy import text

    _, deal = await visible_deal(db, user, deal_id)
    rows = (
        await db.execute(
            text("SELECT * FROM whatif_branches WHERE deal_id = :d ORDER BY created_at DESC"),
            {"d": str(deal.id)},
        )
    ).all()
    return [_branch_out(r, deal_id) for r in rows]


@router.post("/deals/{deal_id}/branches", response_model=BranchOut, status_code=201, responses=RESP)
async def create_branch(deal_id: str, body: BranchIn, user: Reader, db: TenantDb) -> BranchOut:
    import json

    from sqlalchemy import text

    _, deal = await visible_deal(db, user, deal_id)
    row = (await db.execute(text(
        "INSERT INTO whatif_branches (id, dealer_group_id, deal_id, name, base_version, params, created_by) "
        "VALUES (:i, :g, :d, :n, :b, CAST(:p AS jsonb), :u) RETURNING *"),
        {"i": str(new_id()), "g": str(deal.dealer_group_id), "d": str(deal.id), "n": body.name.strip(), "b": body.base_version,
         "p": json.dumps(body.params.model_dump(exclude_none=True)), "u": str(user.id)})).one()  # fmt: skip
    return _branch_out(row, deal_id)


@router.delete("/branches/{branch_id}", status_code=204, responses=RESP)
async def delete_branch(branch_id: UUID, user: Reader, db: TenantDb) -> None:
    from sqlalchemy import text

    done = (
        await db.execute(
            text("DELETE FROM whatif_branches WHERE id = :i RETURNING id"), {"i": str(branch_id)}
        )
    ).first()
    if done is None:
        raise NotFound("Branch not found.")
