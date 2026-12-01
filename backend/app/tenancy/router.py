"""GET /dealers (spec 13.1)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse
from app.tenancy import service
from app.tenancy.schemas import DealerOut

router = APIRouter(tags=["tenancy"])


@router.get("/dealers", response_model=list[DealerOut], responses={401: {"model": ErrorResponse}})
async def dealers(
    user: Annotated[CurrentUser, Depends(require(Action.READ))], db: TenantDb
) -> list[DealerOut]:
    return await service.dealers_for(db, user)
