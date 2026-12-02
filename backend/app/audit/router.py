"""GET /audit-log, POST /audit-log/verify (spec 13.1) and POST /admin/reset.

The audit list is what the caller's tenant may see. Verification recomputes the whole audit chain (read as the owner
role, because a chain cannot be checked from a filtered subset; no row content is returned) and every deal chain of
the caller's dealer group."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app.audit import service as audit
from app.audit.models import AuditLog, JobRun
from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core import clock
from app.core.config import get_settings
from app.core.db import new_id, tenant_session
from app.core.errors import Conflict, ErrorResponse
from app.events.integrity import verify_events
from app.events.models import Deal, DealEvent
from app.review.schemas import AuditEventOut
from app.rules.evaluator import PT
from app.ui.refs import audit_item, public_refs

router = APIRouter()
Auditor = Annotated[CurrentUser, Depends(require(Action.READ_AUDIT))]
Admin = Annotated[CurrentUser, Depends(require(Action.ADMINISTER))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 409, 422)}


class AuditPage(BaseModel):
    items: list[AuditEventOut]
    total: int
    page: int
    page_size: int


class ChainVerification(BaseModel):
    valid: bool
    total: int
    checked: int
    first_invalid_index: int | None
    first_invalid_id: str | None
    reason: str | None
    head_hash: str | None
    verified_at: datetime
    deals_checked: int
    deals_broken: list[str]


class ResetOut(BaseModel):
    job_id: str
    status: str


def _pt_start(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time(), tzinfo=PT)


@router.get("/audit-log", response_model=AuditPage, tags=["audit"], responses=RESP)
async def list_audit(
    user: Auditor, db: TenantDb, actor_id: str | None = None, entity: str | None = None,
    action: Annotated[str | None, Query(description="Matches the start of the action")] = None,
    from_: Annotated[date | None, Query(alias="from")] = None, to: date | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> AuditPage:  # fmt: skip
    query = select(AuditLog)
    if actor_id:
        query = query.where(AuditLog.actor_id == actor_id)
    if entity:
        query = query.where(AuditLog.entity_type == entity)
    if action:
        query = query.where(AuditLog.action.startswith(action))
    if from_:
        query = query.where(AuditLog.at >= _pt_start(from_))
    if to:
        query = query.where(AuditLog.at < _pt_start(to + timedelta(days=1)))
    if q:
        like = f"%{q}%"
        query = query.where(
            or_(AuditLog.action.ilike(like), AuditLog.actor_id.ilike(like), AuditLog.entity_type.ilike(like))
        )
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = (await db.execute(query.order_by(AuditLog.at.desc(), AuditLog.id.desc())
                             .offset((page - 1) * page_size).limit(page_size))).scalars().all()  # fmt: skip
    refs = await public_refs(db, rows)
    return AuditPage(items=[audit_item(r, refs) for r in rows], total=total, page=page, page_size=page_size)


@router.post("/audit-log/verify", response_model=ChainVerification, tags=["audit"], responses=RESP)
async def verify_audit(user: Auditor, db: TenantDb) -> ChainVerification:
    """Recomputes the audit chain and every deal chain of your dealer group."""
    async with tenant_session(None, role="owner") as owner:
        check = await audit.verify(owner)
        total = (await owner.execute(select(func.count()).select_from(AuditLog))).scalar_one()
    broken, n = [], 0
    for deal in (await db.execute(select(Deal))).scalars():
        events = (
            (await db.execute(select(DealEvent).where(DealEvent.deal_id == deal.id).order_by(DealEvent.seq)))
            .scalars()
            .all()
        )
        n += 1
        if verify_events(events).status != "verified":
            broken.append(deal.deal_number)
    return ChainVerification(
        valid=check.valid and not broken, total=total, checked=check.checked,
        first_invalid_index=None if check.valid else check.checked,
        first_invalid_id=str(check.first_bad) if check.first_bad else None, reason=check.reason,
        head_hash=check.head_hash if check.valid else None, verified_at=clock.now(), deals_checked=n, deals_broken=broken,
    )  # fmt: skip


@router.post(
    "/admin/reset",
    response_model=ResetOut,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["admin"],
    responses=RESP,
)
async def admin_reset(user: Admin) -> ResetOut:
    """Only when APP_ENV is local or demo: removes every deal and reseeds through the ingestion API (a Celery job)."""
    if get_settings().app_env not in ("local", "demo"):
        raise Conflict("Reset is only available when APP_ENV is local or demo.")
    job = JobRun(id=new_id(), job_name="admin_reset", status="running", started_at=clock.now(),
                 stats={"requested_by": str(user.id), "stage": "queued"})  # fmt: skip
    async with tenant_session(None) as s:
        s.add(job)
    from app.workers.tasks import admin_reset as task

    task.apply_async(args=(str(job.id), str(user.id)))
    return ResetOut(job_id=str(job.id), status="running")
