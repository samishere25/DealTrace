"""Regulatory inbox, its SSE feed, retirement proposals and the demo replay (spec 13.2).

GET  /regwatch/inbox                   v_regulatory_inbox (in review, pending suggestions and retirements, new watchlist
                                       items) plus AI drafts rejected in the last 30 days, with the reason, and AI
                                       drafts still in draft (blocked_draft: a reviewer can reject them)
GET  /regwatch/inbox/stream            server-sent events from the Redis channel dealtrace:inbox
GET  /rule-retirements                 retirement proposals; POST .../{id}/accept retires the version with the legal end
                                       date as effective_to, .../{id}/reject keeps it
POST /regwatch/replay                  {scenario}: ca_cars_act or ftc_cars_withdrawal (admin; a Celery job)
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi import status as http_status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit.models import JobRun
from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core import clock
from app.core.cache import get_redis
from app.core.db import new_id, tenant_session
from app.core.errors import ErrorResponse, InvalidTransition, NotFound
from app.regwatch.handlers import INBOX_CHANNEL
from app.rules import versioning
from app.rules.models import Rule, RuleRetirementProposal, RuleValidationRun, RuleVersion

router = APIRouter(tags=["regwatch"])
Reviewer = Annotated[CurrentUser, Depends(require(Action.REVIEW_RULE_VERSIONS))]
Accepter = Annotated[CurrentUser, Depends(require(Action.ACCEPT_SUGGESTIONS))]
Admin = Annotated[CurrentUser, Depends(require(Action.ADMINISTER))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 409, 422)}
HEARTBEAT_S = 15.0


class InboxItem(BaseModel):
    item_type: str
    item_id: str
    rule_key: str | None
    title: str
    status: str
    created_at: datetime
    reason: str | None = None


class RetirementOut(BaseModel):
    id: str
    rule_version_id: str
    rule_key: str
    trigger_document_id: str
    trigger_status: str
    proposed_effective_to: date
    status: str
    created_at: datetime


class Decide(BaseModel):
    comment: str = Field(min_length=3, max_length=1000)


class ReplayIn(BaseModel):
    scenario: Literal["ca_cars_act", "ftc_cars_withdrawal"]


class ReplayOut(BaseModel):
    job_id: str
    scenario: str
    status: str


@router.get("/regwatch/inbox", response_model=list[InboxItem], responses=RESP)
async def inbox(user: Reviewer, db: TenantDb) -> list[InboxItem]:
    rows = (
        await db.execute(
            text("SELECT item_type, item_id, rule_key, title, status, created_at FROM v_regulatory_inbox")
        )
    ).mappings()
    items = [InboxItem(**{**dict(r), "item_id": str(r["item_id"])}) for r in rows]
    since = clock.now() - timedelta(days=30)
    rejected = (await db.execute(select(RuleVersion, Rule).join(Rule, Rule.id == RuleVersion.rule_id).where(
        RuleVersion.status == "rejected", RuleVersion.origin == "ai_draft", RuleVersion.created_at >= since))).tuples().all()  # fmt: skip
    latest: dict[str, tuple[RuleVersion, Rule]] = {}
    for (
        v,
        r,
    ) in rejected:  # the most recent rejection per rule; repeated runs over the same law text add no noise
        if r.rule_key not in latest or v.created_at > latest[r.rule_key][0].created_at:
            latest[r.rule_key] = (v, r)
    items += [InboxItem(item_type="rejected_draft", item_id=str(v.id), rule_key=r.rule_key, title=r.title, status=v.status,
                        created_at=v.created_at, reason=v.rejected_reason) for v, r in latest.values()]  # fmt: skip
    # AI drafts that did not reach review: a reviewer can reject them here instead of leaving them in draft.
    blocked = (await db.execute(select(RuleVersion, Rule).join(Rule, Rule.id == RuleVersion.rule_id).where(
        RuleVersion.status == "draft", RuleVersion.origin == "ai_draft"))).tuples().all()  # fmt: skip
    runs = (await db.execute(select(RuleValidationRun).where(
        RuleValidationRun.rule_version_id.in_([v.id for v, _ in blocked])))).scalars().all() if blocked else []  # fmt: skip
    items += [InboxItem(item_type="blocked_draft", item_id=str(v.id), rule_key=r.rule_key, title=r.title, status=v.status,
                        created_at=v.created_at, reason=blocked_reason([x for x in runs if x.rule_version_id == v.id]))
              for v, r in blocked]  # fmt: skip
    return sorted(items, key=lambda i: i.created_at, reverse=True)


EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
STEP_NAMES = {"schema": "schema", "quotes": "quotes", "unit_tests": "tests", "impact_replay": "impact replay"}


def blocked_reason(runs: list[RuleValidationRun]) -> str:
    """Why an AI draft is still in draft, from the latest validation run of each step."""
    latest: dict[str, RuleValidationRun] = {}
    for run in sorted(runs, key=lambda x: x.finished_at or x.started_at or EPOCH):
        latest[run.kind] = run
    failed = [STEP_NAMES[k] for k in STEP_NAMES if k in latest and latest[k].status == "failed"]
    if not latest:
        return "Validation has not run yet."
    if failed:
        return f"Did not pass validation ({', '.join(failed)}); it cannot reach review as drafted."
    return "Waiting for validation to finish."


async def _relay(request: Request, client: Redis) -> AsyncIterator[str]:
    pubsub = client.pubsub()
    await pubsub.subscribe(INBOX_CHANNEL)
    try:
        yield "event: ready\ndata: {}\n\n"
        while not await request.is_disconnected():
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=HEARTBEAT_S)
            if msg is None:
                yield ": heartbeat\n\n"
                continue
            data = json.loads(msg["data"])
            yield f"event: {data.pop('type', 'message')}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
            await asyncio.sleep(0)
    finally:
        await pubsub.unsubscribe(INBOX_CHANNEL)
        await pubsub.aclose()


@router.get("/regwatch/inbox/stream", responses=RESP)
async def inbox_stream(
    request: Request, user: Reviewer, client: Annotated[Redis, Depends(get_redis)]
) -> StreamingResponse:
    return StreamingResponse(_relay(request, client), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})  # fmt: skip


async def _retirement_out(db: Any, p: RuleRetirementProposal) -> RetirementOut:
    v = await db.get(RuleVersion, p.rule_version_id)
    rule = await db.get(Rule, v.rule_id) if v else None
    return RetirementOut(id=str(p.id), rule_version_id=str(p.rule_version_id), rule_key=rule.rule_key if rule else "",
                         trigger_document_id=str(p.trigger_document_id), trigger_status=p.trigger_status,
                         proposed_effective_to=p.proposed_effective_to, status=p.status, created_at=p.created_at)  # fmt: skip


@router.get("/rule-retirements", response_model=list[RetirementOut], responses=RESP)
async def list_retirements(
    user: Reviewer,
    db: TenantDb,
    status: Annotated[Literal["pending", "accepted", "rejected"] | None, Query()] = None,
) -> list[RetirementOut]:
    q = select(RuleRetirementProposal).order_by(RuleRetirementProposal.created_at.desc())
    rows = (await db.execute(q)).scalars().all()
    return [await _retirement_out(db, p) for p in rows if status is None or p.status == status]


async def _proposal(db: Any, pid: UUID) -> RuleRetirementProposal:
    p: RuleRetirementProposal | None = await db.get(RuleRetirementProposal, pid)
    if p is None:
        raise NotFound("Retirement proposal not found.")
    if p.status != "pending":
        raise InvalidTransition(f"This proposal is already {p.status}.")
    return p


@router.post("/rule-retirements/{proposal_id}/accept", response_model=RetirementOut, responses=RESP)
async def accept_retirement(proposal_id: UUID, body: Decide, user: Accepter, db: TenantDb) -> RetirementOut:
    p = await _proposal(db, proposal_id)
    v = await db.get(RuleVersion, p.rule_version_id)
    if v is None:
        raise NotFound("Rule version not found.")
    req = versioning.Request(
        to="retired", actor_id=user.id, comment=body.comment, legal_end_date=p.proposed_effective_to
    )

    def run(s: Session) -> None:
        versioning.transition(s, v, req)

    await db.run_sync(run)
    p.status, p.decided_by, p.decided_at = "accepted", user.id, clock.now()
    return await _retirement_out(db, p)


@router.post("/rule-retirements/{proposal_id}/reject", response_model=RetirementOut, responses=RESP)
async def reject_retirement(proposal_id: UUID, body: Decide, user: Accepter, db: TenantDb) -> RetirementOut:
    p = await _proposal(db, proposal_id)
    p.status, p.decided_by, p.decided_at = "rejected", user.id, clock.now()
    return await _retirement_out(db, p)


@router.post(
    "/regwatch/replay", response_model=ReplayOut, status_code=http_status.HTTP_202_ACCEPTED, responses=RESP
)
async def replay(body: ReplayIn, user: Admin) -> ReplayOut:
    job = JobRun(id=new_id(), job_name=f"regwatch_replay_{body.scenario}", status="running", started_at=clock.now(),
                 stats={"scenario": body.scenario, "requested_by": str(user.id)})  # fmt: skip
    async with tenant_session(None) as s:
        s.add(job)
    from app.workers.tasks import regwatch_replay

    regwatch_replay.apply_async(args=(str(job.id), body.scenario))
    return ReplayOut(job_id=str(job.id), scenario=body.scenario, status="running")
