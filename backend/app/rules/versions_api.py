"""Rule version endpoints (spec 15 phase 7 step 4): GET /rules/{id}/versions, GET /rule-versions/{vid},
POST /rule-versions/{vid}/approve, /request-changes and /reject.

Approval follows the state machine in 8.2: a compliance officer or legal reviewer who is neither the author nor an
editor approves; the system then activates the version at once when its effective date has come (which checks the
law's own status and writes rule.version_activated), or schedules it."""

from __future__ import annotations

import contextlib
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core import clock
from app.core.errors import ErrorResponse, InvalidTransition, NotFound
from app.rules import versioning
from app.rules.models import Rule, RuleCitation, RuleTest, RuleValidationRun, RuleVersion

router = APIRouter(tags=["rules"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
Reviewer = Annotated[CurrentUser, Depends(require(Action.REVIEW_RULE_VERSIONS))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 409, 422)}


class CitationOut(BaseModel):
    quoted_text: str
    verification: str
    char_start: int | None
    char_end: int | None


class TestOut(BaseModel):
    name: str
    expected: str
    given: str | None


class RunOut(BaseModel):
    kind: str
    status: str
    summary: dict[str, Any] | None
    finished_at: datetime | None


class RuleVersionOut(BaseModel):
    id: str
    rule_id: str
    rule_key: str
    version_no: int
    status: str
    origin: str
    effective_from: date
    effective_to: date | None
    created_by: str | None
    approved_by: str | None
    approved_at: datetime | None
    rejected_reason: str | None
    card: dict[str, Any]
    citations: list[CitationOut]
    tests: list[TestOut]
    validation: list[RunOut]


class Comment(BaseModel):
    comment: str = Field(min_length=3, max_length=1000)


class ApproveIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


async def _version(session: AsyncSession, vid: UUID) -> tuple[RuleVersion, Rule]:
    v = await session.get(RuleVersion, vid)
    rule = await session.get(Rule, v.rule_id) if v else None
    if v is None or rule is None:
        raise NotFound("Rule version not found.")
    return v, rule


async def _out(session: AsyncSession, v: RuleVersion, rule: Rule) -> RuleVersionOut:
    cites = (
        (await session.execute(select(RuleCitation).where(RuleCitation.rule_version_id == v.id)))
        .scalars()
        .all()
    )
    tests = (await session.execute(select(RuleTest).where(RuleTest.rule_version_id == v.id))).scalars().all()
    runs = (await session.execute(select(RuleValidationRun).where(RuleValidationRun.rule_version_id == v.id)
                                  .order_by(RuleValidationRun.started_at))).scalars().all()  # fmt: skip
    return RuleVersionOut(
        id=str(v.id), rule_id=str(rule.id), rule_key=rule.rule_key, version_no=v.version_no, status=v.status,
        origin=v.origin, effective_from=v.effective_from, effective_to=v.effective_to,
        created_by=str(v.created_by) if v.created_by else None, approved_by=str(v.approved_by) if v.approved_by else None,
        approved_at=v.approved_at, rejected_reason=v.rejected_reason, card=v.definition,
        citations=[CitationOut(quoted_text=c.quoted_text, verification=c.verification, char_start=c.char_start,
                               char_end=c.char_end) for c in cites],
        tests=[TestOut(name=t.name, expected=t.expected, given=(t.deal_fixture or {}).get("given")) for t in tests],
        validation=[RunOut(kind=r.kind, status=r.status, summary=r.summary, finished_at=r.finished_at) for r in runs],
    )  # fmt: skip


@router.get("/rules/{rule_id}/versions", response_model=list[RuleVersionOut], responses=RESP)
async def list_versions(rule_id: str, user: Reader, db: TenantDb) -> list[RuleVersionOut]:
    rule = (await db.execute(select(Rule).where(Rule.rule_key == rule_id))).scalars().first()
    if rule is None:
        raise NotFound(f"Rule {rule_id} was not found.")
    versions = (await db.execute(select(RuleVersion).where(RuleVersion.rule_id == rule.id)
                                 .order_by(RuleVersion.version_no.desc()))).scalars().all()  # fmt: skip
    return [await _out(db, v, rule) for v in versions]


@router.get("/rule-versions/{version_id}", response_model=RuleVersionOut, responses=RESP)
async def get_version(version_id: UUID, user: Reader, db: TenantDb) -> RuleVersionOut:
    v, rule = await _version(db, version_id)
    return await _out(db, v, rule)


async def _transition(db: AsyncSession, v: RuleVersion, req: versioning.Request) -> None:
    def run(s: Session) -> None:
        versioning.transition(s, v, req)  # the async session's sync session holds v

    await db.run_sync(run)
    await db.refresh(v)


@router.post("/rule-versions/{version_id}/approve", response_model=RuleVersionOut, responses=RESP)
async def approve(version_id: UUID, body: ApproveIn, user: Reviewer, db: TenantDb) -> RuleVersionOut:
    """in_review -> approved (four-eyes), then the system activates it now or schedules it for its effective date."""
    v, rule = await _version(db, version_id)
    await _transition(db, v, versioning.Request(to="approved", actor_id=user.id, comment=body.note))
    today = clock.now().date()
    next_step: versioning.Status = "active" if v.effective_from <= today else "scheduled"
    # A blocked activation (e.g. a cited document no longer in force) leaves the version approved.
    with contextlib.suppress(InvalidTransition):
        await _transition(db, v, versioning.Request(to=next_step, today=today))
    return await _out(db, v, rule)


@router.post("/rule-versions/{version_id}/request-changes", response_model=RuleVersionOut, responses=RESP)
async def request_changes(version_id: UUID, body: Comment, user: Reviewer, db: TenantDb) -> RuleVersionOut:
    v, rule = await _version(db, version_id)
    await _transition(
        db, v, versioning.Request(to="changes_requested", actor_id=user.id, comment=body.comment)
    )
    return await _out(db, v, rule)


@router.post("/rule-versions/{version_id}/reject", response_model=RuleVersionOut, responses=RESP)
async def reject(version_id: UUID, body: Comment, user: Reviewer, db: TenantDb) -> RuleVersionOut:
    v, rule = await _version(db, version_id)
    await _transition(db, v, versioning.Request(to="rejected", actor_id=user.id, comment=body.comment))
    return await _out(db, v, rule)
