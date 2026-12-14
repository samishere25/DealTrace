"""GET /time-machine/timeline and POST /time-machine/replay.

Read-only by construction: the replay evaluates in memory and stores nothing, so a reviewer can drag the slider
across years of rulebook changes without touching a deal, a finding or the audit chain.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.errors import ErrorResponse
from app.timemachine import service
from app.timemachine.schemas import ReplayIn, ReplayOut, TimelineOut

router = APIRouter(tags=["time-machine"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}


@router.get("/time-machine/timeline", response_model=TimelineOut, responses=RESP)
async def timeline(user: Reader, db: TenantDb) -> TimelineOut:
    """The slider's range and its stops: every date on which a rule version takes effect, is scheduled or retires."""
    return await service.timeline(db, user)


@router.post("/time-machine/replay", response_model=ReplayOut, responses=RESP)
async def replay(body: ReplayIn, user: Reader, db: TenantDb) -> ReplayOut:
    """Replay the scope's stored deals against the rulebook of one date and compare with their own-date verdict.

    A simulation: no findings, no deal events and no audit entries are written.
    """
    return await service.replay(db, user, body)
