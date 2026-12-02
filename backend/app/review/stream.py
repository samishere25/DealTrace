"""SSE GET /stream/queue (spec 15 phase 7 step 5). The worker turns each finding.opened outbox row into a message on
the dealer group's Redis channel; the API relays the channel to the browser as server-sent events, with a heartbeat
comment every 15 seconds so proxies keep the connection open."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Any
from uuid import UUID

import redis
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, require
from app.auth.permissions import Action
from app.core.cache import get_redis
from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.review.pipeline import TOPIC_FINDING_OPENED
from app.workers.outbox import handles

router = APIRouter()
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
HEARTBEAT_S = 15.0


def channel(dealer_group_id: UUID | str) -> str:
    return f"dealtrace:queue:{dealer_group_id}"


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@handles(TOPIC_FINDING_OPENED)
def publish_finding(session: Session, payload: dict[str, Any], dealer_group_id: UUID | None) -> None:
    if dealer_group_id is None:
        return
    client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        client.publish(channel(dealer_group_id), json.dumps({"type": "finding.opened", **payload}))
    finally:
        client.close()


async def events(request: Request, client: Redis, group_id: UUID) -> AsyncIterator[str]:
    pubsub = client.pubsub()
    await pubsub.subscribe(channel(group_id))
    try:
        yield sse("ready", {"channel": "queue"})
        while not await request.is_disconnected():
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=HEARTBEAT_S)
            if msg is None:
                yield ": heartbeat\n\n"
                continue
            data = json.loads(msg["data"])
            yield sse(str(data.pop("type", "message")), data)
            await asyncio.sleep(0)
    finally:
        await pubsub.unsubscribe(channel(group_id))
        await pubsub.aclose()


@router.get("/stream/queue", tags=["findings"])
async def stream_queue(
    request: Request, user: Reader, client: Annotated[Redis, Depends(get_redis)]
) -> StreamingResponse:
    """Server-sent events: `finding.opened` with {finding_id, deal_id, rule_key} for your dealer group."""
    if user.dealer_group_id is None:
        raise ValidationFailed("The queue stream needs a user that belongs to a dealer group.")
    return StreamingResponse(events(request, client, user.dealer_group_id), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})  # fmt: skip
