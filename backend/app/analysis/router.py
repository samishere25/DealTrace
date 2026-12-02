"""GET /deals/{id}/diff, GET /deals/{id}/benefit-checks, POST /deals/{id}/what-if, GET /deals/{id}/dependency-graph
(spec 13.2). Shapes match frontend/src/types."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.analysis import schemas as s
from app.analysis import service
from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse

router = APIRouter(tags=["deals"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}
VersionNo = Annotated[int | None, Query(ge=1)]


@router.get("/deals/{deal_id}/diff", response_model=s.VersionDiffOut, responses=RESP)
async def get_diff(
    deal_id: str, user: Reader, db: TenantDb, from_: Annotated[int | None, Query(alias="from", ge=1)] = None,
    to: VersionNo = None,
) -> s.VersionDiffOut:  # fmt: skip
    """Version `from` (default 1, the first agreed price) against `to` (default the latest)."""
    return await service.diff(db, user, deal_id, from_, to)


@router.get("/deals/{deal_id}/benefit-checks", response_model=list[s.BenefitCheckOut], responses=RESP)
async def get_benefit_checks(deal_id: str, user: Reader, db: TenantDb) -> list[s.BenefitCheckOut]:
    """One check per product on the latest version; GAP and VSC come from the simulators."""
    return await service.benefit(db, user, deal_id)


@router.post("/deals/{deal_id}/what-if", response_model=s.WhatIfOut, responses=RESP)
async def post_what_if(deal_id: str, body: s.WhatIfRequest, user: Reader, db: TenantDb) -> s.WhatIfOut:
    """Recalculate without products, or with another term or APR. Nothing is stored."""
    return await service.whatif(db, user, deal_id, body)


@router.get("/deals/{deal_id}/dependency-graph", response_model=s.DependencyGraphOut, responses=RESP)
async def get_dependency_graph(
    deal_id: str, user: Reader, db: TenantDb, from_: Annotated[int | None, Query(alias="from", ge=1)] = None,
    version: VersionNo = None,
) -> s.DependencyGraphOut:  # fmt: skip
    """Finance inputs and outputs with values; `version` is the version explained (default the latest)."""
    return await service.graph(db, user, deal_id, from_, version)
