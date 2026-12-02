"""POST /synthetic/jobs and GET /synthetic/jobs/{id} (spec 13.1): a Celery job that generates a batch and posts
its events to ingestion; progress comes from job_runs.stats."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.audit.models import JobRun
from app.auth.deps import CurrentUser, require
from app.auth.permissions import Action
from app.core import clock
from app.core.db import new_id, tenant_session
from app.core.errors import ErrorResponse, NotFound, ValidationFailed

router = APIRouter(tags=["synthetic"])
JOB_NAME = "synthetic.generate"
ERR: dict[int | str, dict[str, Any]] = {401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}}


class SyntheticJobParams(BaseModel):
    deal_count: int = Field(ge=10, le=10_000)
    seed: int | None = Field(default=None, ge=0)
    # Optional deal mix; left out, the batch follows the calibrated dataset spec.
    products_per_deal: float | None = Field(default=None, ge=0, le=6)
    vsc_rate: float | None = Field(default=None, ge=0, le=1)
    gap_rate: float | None = Field(default=None, ge=0, le=1)
    issue_rate: float | None = Field(default=None, ge=0, le=1)
    detectors: list[str] | None = Field(default=None, max_length=30)


class SyntheticJobOut(BaseModel):
    id: str
    created_at: datetime
    params: dict[str, Any]
    status: Literal["running", "completed", "failed"]
    progress: int
    stage: str
    result: dict[str, Any] | None
    error: str | None = None


def _out(job: JobRun) -> SyntheticJobOut:
    stats = job.stats or {}
    state: Literal["running", "completed", "failed"] = (
        "completed" if job.status == "succeeded" else "failed" if job.status == "failed" else "running"
    )
    return SyntheticJobOut(
        id=str(job.id), created_at=job.started_at, params=stats.get("params", {}), status=state,
        progress=int(stats.get("progress", 100 if state == "completed" else 0)), stage=stats.get("stage", ""),
        result=stats.get("result"), error=stats.get("error"),
    )  # fmt: skip


@router.post(
    "/synthetic/jobs", response_model=SyntheticJobOut, status_code=status.HTTP_202_ACCEPTED, responses=ERR
)
async def start_job(
    body: SyntheticJobParams, user: Annotated[CurrentUser, Depends(require(Action.ADMINISTER))]
) -> SyntheticJobOut:
    if user.dealer_group_id is None:
        raise ValidationFailed("Synthetic jobs need a user that belongs to a dealer group.")
    seed = body.seed if body.seed is not None else int(clock.now().timestamp())
    job = JobRun(
        id=new_id(), job_name=JOB_NAME, status="running", started_at=clock.now(),
        stats={"params": {**body.model_dump(exclude_none=True), "seed": seed}, "progress": 0, "stage": "queued",
               "dealer_group_id": str(user.dealer_group_id)},
    )  # fmt: skip
    async with tenant_session(None) as s:
        s.add(job)
    from app.workers.tasks import synthetic_generate

    result = synthetic_generate.apply_async(args=(str(job.id),))
    async with tenant_session(None) as s:
        row = await s.get(JobRun, job.id)
        if row is not None:
            row.celery_task_id = result.id
            job = row
    return _out(job)


@router.get(
    "/synthetic/jobs/{job_id}",
    response_model=SyntheticJobOut,
    responses={**ERR, 404: {"model": ErrorResponse}},
)
async def get_job(
    job_id: UUID, user: Annotated[CurrentUser, Depends(require(Action.ADMINISTER))]
) -> SyntheticJobOut:
    async with tenant_session(None) as s:
        job = (
            await s.execute(select(JobRun).where(JobRun.id == job_id, JobRun.job_name == JOB_NAME))
        ).scalar_one_or_none()
    if job is None or (job.stats or {}).get("dealer_group_id") != str(user.dealer_group_id):
        raise NotFound("Synthetic job not found.")
    return _out(job)
