"""GET /api/v1/health: checks the database, Redis and MinIO (spec 13.1)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

import anyio
import boto3
from botocore.config import Config as BotoConfig
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import APP_VERSION, Settings, get_settings
from app.core.db import async_engine

CHECK_TIMEOUT_S = 3.0
_STARTED = time.monotonic()

router = APIRouter(tags=["ops"])


class CheckResult(BaseModel):
    status: Literal["ok", "error"]
    latency_ms: int
    error: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    uptime_s: int
    checks: dict[str, CheckResult]


CheckFn = Callable[[Settings], Awaitable[None]]


async def check_database(_: Settings) -> None:
    async with async_engine("app").connect() as conn:
        await conn.execute(text("SELECT 1"))


async def check_redis(settings: Settings) -> None:
    client = Redis.from_url(settings.redis_url, socket_connect_timeout=CHECK_TIMEOUT_S)
    try:
        await client.ping()
    finally:
        await client.aclose()


def _head_buckets(settings: Settings) -> None:
    s3 = boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key.get_secret_value(),
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        region_name="us-east-1",
        config=BotoConfig(
            connect_timeout=CHECK_TIMEOUT_S, read_timeout=CHECK_TIMEOUT_S, retries={"max_attempts": 1}
        ),
    )
    for bucket in (settings.s3_bucket_docs, settings.s3_bucket_models):
        s3.head_bucket(Bucket=bucket)


async def check_minio(settings: Settings) -> None:
    await anyio.to_thread.run_sync(_head_buckets, settings)


CHECKS: dict[str, CheckFn] = {"database": check_database, "redis": check_redis, "minio": check_minio}


def get_checks() -> dict[str, CheckFn]:
    return CHECKS


async def _run(fn: CheckFn, settings: Settings) -> CheckResult:
    start = time.perf_counter()
    try:
        await asyncio.wait_for(fn(settings), timeout=CHECK_TIMEOUT_S)
    except Exception as exc:
        # Only the exception type: messages can carry hosts or credentials.
        error = "timeout" if isinstance(exc, TimeoutError) else type(exc).__name__
        return CheckResult(status="error", latency_ms=_ms(start), error=error)
    return CheckResult(status="ok", latency_ms=_ms(start))


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthResponse, "description": "A dependency is down"}},
)
async def health(
    settings: Annotated[Settings, Depends(get_settings)],
    checks: Annotated[dict[str, CheckFn], Depends(get_checks)],
) -> JSONResponse:
    names = list(checks)
    results = await asyncio.gather(*(_run(checks[n], settings) for n in names))
    by_name = dict(zip(names, results, strict=True))
    ok = all(r.status == "ok" for r in results)
    body = HealthResponse(
        status="ok" if ok else "degraded",
        version=APP_VERSION,
        uptime_s=int(time.monotonic() - _STARTED),
        checks=by_name,
    )
    return JSONResponse(status_code=200 if ok else 503, content=body.model_dump(mode="json"))
