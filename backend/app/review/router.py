"""GET /findings, GET /findings/{id}, POST /findings/{id}/decision, GET/PATCH /notifications, GET /dashboard/summary
(spec 13.1). Shapes match frontend/src/types."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse
from app.review import schemas as s
from app.review import service

router = APIRouter()
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
Decider = Annotated[CurrentUser, Depends(require(Action.DECIDE_FINDING))]
LegalReviewer = Annotated[CurrentUser, Depends(require(Action.ADD_LEGAL_NOTE))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 409, 422)}
FrontendStatus = Literal["Open", "In review", "Escalated", "Resolved", "Dismissed", "open", "closed"]


@router.get("/findings", response_model=s.FindingList, tags=["findings"], responses=RESP)
async def list_findings(
    user: Reader, db: TenantDb,
    status: Annotated[list[FrontendStatus] | None, Query(description="Frontend statuses, or open / closed")] = None,
    severity: Annotated[list[Literal["low", "medium", "high", "critical"]] | None, Query()] = None,
    type: Annotated[list[str] | None, Query(description="Frontend finding types or rule-key suffixes")] = None,
    dealer_id: UUID | None = None, deal_id: str | None = None, assignee_id: UUID | None = None,
    min_refund: Decimal | None = None, q: Annotated[str | None, Query(max_length=100)] = None,
    sort: Literal["priority", "severity", "detected_at", "refund_exposure", "customer_exposure", "uncertainty"] = "priority",
    direction: Literal["asc", "desc"] = "desc",
    page: Annotated[int, Query(ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> s.FindingList:  # fmt: skip
    status_arg: list[str] | str | None = list(status) if status else None
    if status and len(status) == 1 and status[0] in ("open", "closed"):
        status_arg = status[0]
    return await service.list_findings(
        db, user, status=status_arg, severity=severity, types=type, dealer_id=dealer_id, deal_id=deal_id,
        assignee_id=assignee_id, min_refund=min_refund, q=q, sort=sort, direction=direction, page=page, page_size=page_size,
    )  # fmt: skip


@router.get("/findings/{finding_id}", response_model=s.FindingDetail, tags=["findings"], responses=RESP)
async def get_finding(finding_id: str, user: Reader, db: TenantDb) -> s.FindingDetail:
    """The finding with its evidence, rule version and decisions. Records that the evidence was viewed."""
    return await service.get_finding(db, user, finding_id)


@router.post(
    "/findings/{finding_id}/decision", response_model=s.SaveDecisionResult, tags=["findings"], responses=RESP
)
async def post_decision(
    finding_id: str, body: s.DecisionIn, user: Decider, db: TenantDb
) -> s.SaveDecisionResult:
    """Body {action | decision, reason_code, note}. Applies spec 8.3 (plus accepted) and writes finding_reviews and
    audit_log. Compliance officers only."""
    return await service.decide(db, user, finding_id, body)


@router.post(
    "/findings/{finding_id}/legal-note",
    response_model=s.SaveDecisionResult,
    tags=["findings"],
    responses=RESP,
)
async def post_legal_note(
    finding_id: str, body: s.LegalNoteIn, user: LegalReviewer, db: TenantDb
) -> s.SaveDecisionResult:
    """A legal reviewer's note on an escalated finding. Never changes the status; logged in the audit chain."""
    return await service.add_legal_note(db, user, finding_id, body)


@router.get("/notifications", response_model=list[s.NotificationOut], tags=["notifications"], responses=RESP)
async def list_notifications(user: Reader, db: TenantDb) -> list[s.NotificationOut]:
    return await service.list_notifications(db, user)


@router.patch(
    "/notifications/{notification_id}",
    response_model=s.NotificationOut,
    tags=["notifications"],
    responses=RESP,
)
async def patch_notification(
    notification_id: UUID, body: s.NotificationPatch, user: Reader, db: TenantDb
) -> s.NotificationOut:
    return await service.mark_notification(db, user, notification_id, body.read)


@router.post("/notifications/read-all", tags=["notifications"], responses=RESP)
async def read_all(user: Reader, db: TenantDb) -> dict[str, int]:
    return {"updated": await service.mark_all_read(db, user)}


@router.get("/dashboard/summary", response_model=s.DashboardSummary, tags=["dashboard"], responses=RESP)
async def dashboard_summary(
    user: Reader, db: TenantDb, dealer_id: UUID | None = None, range: Literal["7d", "30d"] = "30d",
) -> s.DashboardSummary:  # fmt: skip
    """KPIs, series and top deals. The range ends on the last day with deal activity (`as_of`)."""
    return await service.dashboard(db, user, dealer_id, range)
