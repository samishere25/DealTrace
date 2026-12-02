"""Rule version endpoints (spec 15 phase 7 step 4): GET /rules/{id}/versions, GET /rule-versions/{vid},
POST /rule-versions/{vid}/approve, /request-changes and /reject; phase 8 adds POST /rules/{id}/versions (a human
draft), PATCH /rule-versions/{vid} (edit a draft or a version with changes requested) and
POST /rule-versions/{vid}/validate (the validation chain, as a Celery job).

Approval follows the state machine in 8.2: a compliance officer or legal reviewer who is neither the author nor an
editor approves; the system then activates the version at once when its effective date has come (which checks the
law's own status and writes rule.version_activated), or schedules it."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core import clock
from app.core.db import new_id
from app.core.errors import ErrorResponse, InvalidTransition, NotFound, ValidationFailed
from app.events.canonical import canonical_hash
from app.regwatch.models import DocumentSection, DocumentVersion, LegalDocument
from app.rules import card_schema as cs
from app.rules import versioning
from app.rules.load_gold import CardReport, add_citations
from app.rules.models import Rule, RuleCitation, RuleConflict, RuleTest, RuleValidationRun, RuleVersion

router = APIRouter(tags=["rules"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
Reviewer = Annotated[CurrentUser, Depends(require(Action.REVIEW_RULE_VERSIONS))]
Editor = Annotated[CurrentUser, Depends(require(Action.EDIT_DRAFT_RULES))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 409, 422)}


class CitationOut(BaseModel):
    quoted_text: str
    verification: str
    char_start: int | None
    char_end: int | None
    # Where the quote sits, for the reviewer: the law's citation and section, the section text, and the quote's span
    # inside that text (offsets above are into the whole document).
    document: str | None = None
    section_ref: str | None = None
    section_text: str | None = None
    highlight_start: int | None = None
    highlight_end: int | None = None


class ConflictOut(BaseModel):
    other_rule_key: str
    other_version_no: int
    conflict_type: str
    explanation: str | None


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
    conflicts: list[ConflictOut] = []
    activation_error: str | None = None


class Comment(BaseModel):
    comment: str = Field(min_length=3, max_length=1000)


class DraftIn(BaseModel):
    card: dict[str, Any]
    effective_from: date | None = None


class ValidateOut(BaseModel):
    rule_version_id: str
    status: str


class ApproveIn(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


async def _version(session: AsyncSession, vid: UUID) -> tuple[RuleVersion, Rule]:
    v = await session.get(RuleVersion, vid)
    rule = await session.get(Rule, v.rule_id) if v else None
    if v is None or rule is None:
        raise NotFound("Rule version not found.")
    return v, rule


async def _citation(session: AsyncSession, c: RuleCitation) -> CitationOut:
    section = await session.get(DocumentSection, c.section_id)
    dv = await session.get(DocumentVersion, c.document_version_id)
    doc = await session.get(LegalDocument, dv.document_id) if dv else None
    start = end = None
    if section is not None and c.char_start is not None and c.char_end is not None:
        start, end = c.char_start - section.char_start, c.char_end - section.char_start
        if not (0 <= start <= end <= len(section.text)):
            start = end = None
    return CitationOut(
        quoted_text=c.quoted_text, verification=c.verification, char_start=c.char_start, char_end=c.char_end,
        document=(doc.citation or doc.external_id) if doc else None, section_ref=section.section_ref if section else None,
        section_text=section.text if section else None, highlight_start=start, highlight_end=end,
    )  # fmt: skip


async def _conflicts(session: AsyncSession, v: RuleVersion) -> list[ConflictOut]:
    q = (select(RuleConflict, RuleVersion, Rule).join(RuleVersion, RuleVersion.id == RuleConflict.other_rule_version_id)
         .join(Rule, Rule.id == RuleVersion.rule_id).where(RuleConflict.rule_version_id == v.id))  # fmt: skip
    return [ConflictOut(other_rule_key=r.rule_key, other_version_no=o.version_no, conflict_type=c.conflict_type,
                        explanation=c.explanation) for c, o, r in (await session.execute(q)).tuples()]  # fmt: skip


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
        citations=[await _citation(session, c) for c in cites],
        conflicts=await _conflicts(session, v),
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
    # A blocked activation (e.g. "Cannot activate: cited document is withdrawn") leaves the version approved, and the
    # reason is returned.
    blocked: str | None = None
    try:
        await _transition(db, v, versioning.Request(to=next_step, today=today))
    except InvalidTransition as exc:
        blocked = exc.message
    out = await _out(db, v, rule)
    out.activation_error = blocked
    return out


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


def _card(raw: dict[str, Any]) -> cs.RuleCard:
    try:
        card = cs.RuleCard.model_validate(raw)
    except ValidationError as exc:
        raise ValidationFailed(f"The card does not match rulecard-v1: {exc.errors()[:3]}") from exc
    if sorted(card.inputs) != cs.compute_inputs(card.check):
        card = cs.RuleCard.model_validate({**raw, "inputs": cs.compute_inputs(card.check)})
    return card


async def _verify_citations(db: AsyncSession, v: RuleVersion, card: cs.RuleCard) -> None:
    await db.execute(delete(RuleCitation).where(RuleCitation.rule_version_id == v.id))

    def run(s: Session) -> None:
        add_citations(s, v, card, CardReport(card.rule_key))

    await db.run_sync(run)


@router.post("/rules/{rule_id}/versions", response_model=RuleVersionOut, status_code=201, responses=RESP)
async def create_draft(rule_id: str, body: DraftIn, user: Editor, db: TenantDb) -> RuleVersionOut:
    """A human draft of a new version (or a new rule, when the key is new). Quotes are verified at once."""
    card = _card({**body.card, "rule_key": rule_id})
    rule = (await db.execute(select(Rule).where(Rule.rule_key == rule_id))).scalars().first()
    if rule is None:
        rule = Rule(
            id=new_id(),
            rule_key=rule_id,
            jurisdiction=card.jurisdiction,
            title=card.title,
            category=card.category,
        )
        db.add(rule)
        await db.flush()
    number = (
        await db.execute(select(func.max(RuleVersion.version_no)).where(RuleVersion.rule_id == rule.id))
    ).scalar() or 0
    raw = card.model_dump(mode="json", exclude_none=True)
    v = RuleVersion(id=new_id(), rule_id=rule.id, version_no=number + 1, status="draft", definition=raw,
                    definition_sha256=canonical_hash(raw), effective_from=body.effective_from or clock.now().date(),
                    origin="human", created_by=user.id)  # fmt: skip
    db.add(v)
    await db.flush()
    await _verify_citations(db, v, card)
    return await _out(db, v, rule)


@router.patch("/rule-versions/{version_id}", response_model=RuleVersionOut, responses=RESP)
async def edit_draft(version_id: UUID, body: DraftIn, user: Editor, db: TenantDb) -> RuleVersionOut:
    """Edit a card in draft or changes_requested (a version with changes requested goes back to draft and the editor is
    recorded, so they cannot approve it). Validation must run again."""
    v, rule = await _version(db, version_id)
    if v.status == "changes_requested":
        await _transition(db, v, versioning.Request(to="draft", actor_id=user.id, comment="edited"))
    elif v.status != "draft":
        raise InvalidTransition(
            f"Only a draft or a version with changes requested can be edited (this one is {v.status})."
        )
    card = _card({**body.card, "rule_key": rule.rule_key})
    raw = card.model_dump(mode="json", exclude_none=True)
    v.definition, v.definition_sha256 = raw, canonical_hash(raw)
    if body.effective_from:
        v.effective_from = body.effective_from
    if user.id not in (v.edited_by or []) and v.created_by != user.id:
        v.edited_by = [*(v.edited_by or []), user.id]
    await db.flush()
    await _verify_citations(db, v, card)
    return await _out(db, v, rule)


@router.post(
    "/rule-versions/{version_id}/validate", response_model=ValidateOut, status_code=202, responses=RESP
)
async def validate(version_id: UUID, user: Editor, db: TenantDb) -> ValidateOut:
    """Runs the validation chain (11.5) as a Celery job; the version moves to in_review when steps 1 to 4 pass."""
    v, _ = await _version(db, version_id)
    if v.status != "draft":
        raise InvalidTransition(f"Only a draft can be validated (this one is {v.status}).")
    from app.workers.tasks import regwatch_validate

    regwatch_validate.apply_async(args=(str(v.id),))
    return ValidateOut(rule_version_id=str(v.id), status="queued")
