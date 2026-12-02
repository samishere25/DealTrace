"""GET /api/v1/ops/status (admin, spec 14.1): outbox lag and dead rows, last poll and last success per legal source, the
latest hash checkpoint and the Celery queue lengths. Read as the owner role because the outbox and checkpoints span
every dealer group; nothing but counts and times is returned."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text

from app.auth.deps import CurrentUser, require
from app.auth.permissions import Action
from app.core import clock
from app.core.cache import get_redis
from app.core.db import tenant_session
from app.core.errors import ErrorResponse

router = APIRouter(tags=["ops"])
Admin = Annotated[CurrentUser, Depends(require(Action.ADMINISTER))]
QUEUES = ("celery", "regwatch")


class SourceStatus(BaseModel):
    system: str
    last_polled_at: datetime | None
    last_success_at: datetime | None


class OpsStatus(BaseModel):
    checked_at: datetime
    outbox_pending: int
    outbox_lag_seconds: float
    outbox_dead: int
    sources: list[SourceStatus]
    latest_checkpoint_at: datetime | None
    latest_checkpoint_deals: int | None
    queues: dict[str, int]


@router.get(
    "/ops/status", response_model=OpsStatus, responses={c: {"model": ErrorResponse} for c in (401, 403)}
)
async def ops_status(user: Admin, client: Annotated[Redis, Depends(get_redis)]) -> OpsStatus:
    now = clock.now()
    async with tenant_session(None, role="owner") as s:
        pending = (
            await s.execute(
                text(
                    "SELECT count(*), min(available_at) FROM outbox WHERE processed_at IS NULL AND attempts < 5"
                )
            )
        ).one()
        dead = (
            await s.execute(text("SELECT count(*) FROM outbox WHERE processed_at IS NULL AND attempts >= 5"))
        ).scalar_one()
        sources = (
            await s.execute(
                text("SELECT system, last_polled_at, last_success_at FROM legal_sources ORDER BY system")
            )
        ).all()
        cp = (
            await s.execute(
                text(
                    "SELECT created_at, deal_count FROM event_hash_checkpoints ORDER BY created_at DESC LIMIT 1"
                )
            )
        ).first()
    queues: dict[str, int] = {}
    for q in QUEUES:
        try:
            queues[q] = int(await client.llen(q))
        except Exception:
            queues[q] = -1
    oldest: Any = pending[1]
    return OpsStatus(
        checked_at=now, outbox_pending=int(pending[0]), outbox_lag_seconds=round((now - oldest).total_seconds(), 1) if oldest else 0.0,
        outbox_dead=int(dead), sources=[SourceStatus(system=r[0], last_polled_at=r[1], last_success_at=r[2]) for r in sources],
        latest_checkpoint_at=cp[0] if cp else None, latest_checkpoint_deals=cp[1] if cp else None, queues=queues,
    )  # fmt: skip
