"""POST /ingest/events and the deal read API (spec 13.1, 13.2)."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.auth.deps import ApiClientPrincipal, CurrentUser, TenantDb, require, require_api_client
from app.auth.permissions import Action
from app.core.errors import ErrorResponse
from app.events import service
from app.events.schemas import DealEventOut, DealList, DealOut, IngestRequest, IngestResponse, IntegrityOut

router = APIRouter()
ERR: dict[int | str, dict[str, Any]] = {401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}}
NOT_FOUND: dict[int | str, dict[str, Any]] = {**ERR, 404: {"model": ErrorResponse}}
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]


@router.post("/ingest/events", response_model=IngestResponse, tags=["ingestion"], responses=ERR)
async def ingest_events(
    body: IngestRequest, client: Annotated[ApiClientPrincipal, Depends(require_api_client("events:write"))]
) -> IngestResponse:
    """Up to 100 catalog events per call, idempotent by (source, idempotency_key). Header: X-API-Key."""
    return await service.ingest(client, body.events)


@router.get("/deals", response_model=DealList, tags=["deals"], responses=ERR)
async def list_deals(
    user: Reader,
    db: TenantDb,
    dealer_id: UUID | None = None,
    status: Annotated[
        list[Literal["In review", "Ready to fund", "Funded", "On hold"]] | None, Query()
    ] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sort: Literal[
        "risk_score", "deal_date", "refund_exposure", "customer_exposure", "open_findings"
    ] = "risk_score",
    direction: Literal["asc", "desc"] = "desc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 25,
) -> DealList:
    return await service.list_deals(
        db, user, dealer_id=dealer_id, statuses=list(status) if status else None, q=q, sort=sort,
        direction=direction, page=page, page_size=page_size,
    )  # fmt: skip


@router.get("/deals/{deal_id}", response_model=DealOut, tags=["deals"], responses=NOT_FOUND)
async def get_deal(deal_id: str, user: Reader, db: TenantDb) -> DealOut:
    return await service.get_deal(db, user, deal_id)


@router.get("/deals/{deal_id}/events", response_model=list[DealEventOut], tags=["deals"], responses=NOT_FOUND)
async def get_events(deal_id: str, user: Reader, db: TenantDb) -> list[DealEventOut]:
    return await service.deal_events(db, user, deal_id)


@router.get("/deals/{deal_id}/integrity", response_model=IntegrityOut, tags=["deals"], responses=NOT_FOUND)
async def get_integrity(deal_id: str, user: Reader, db: TenantDb) -> IntegrityOut:
    """Recomputes the deal's hash chain from seq 1."""
    return await service.deal_integrity(db, user, deal_id)
