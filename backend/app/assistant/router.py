"""POST /deals/{id}/agent-summary, POST and GET /deals/{id}/assistant/messages, POST and GET /assistant/messages (the
group assistant, "Ask DealTrace"), GET /integrations/status (spec 12.4, 13.1). Answers stream as server-sent events; the tools run on the read-only assistant role, and every exchange is saved
to assistant_threads and assistant_messages (through the app role)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.assistant import graph
from app.assistant.models import AssistantMessage, AssistantThread
from app.assistant.tools import Ctx
from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core.config import get_settings
from app.core.db import new_id, tenant_session
from app.core.errors import ErrorResponse, NotFound, ValidationFailed
from app.events.service import visible_deal

router = APIRouter(tags=["assistant"])
User = Annotated[CurrentUser, Depends(require(Action.USE_ASSISTANT))]
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}


class MessageIn(BaseModel):
    message: str = Field(min_length=2, max_length=2000)
    thread_id: UUID | None = None


class MessageOut(BaseModel):
    id: str
    thread_id: str
    role: str
    content: str | None
    tool_name: str | None
    model: str | None
    latency_ms: int | None
    created_at: datetime


class IntegrationsOut(BaseModel):
    groq: bool
    groq_keys: int
    groq_active_key: int | None
    model: str
    openstates: bool
    regwatch_mode: str
    llm_cache_mode: str


async def _deal_uuid(db: TenantDb, user: CurrentUser, deal_number: str) -> UUID:
    _, deal = await visible_deal(db, user, deal_number)
    deal_id: UUID = deal.id
    return deal_id


async def _stream(user: CurrentUser, deal_number: str, deal_uuid: UUID | None, question: str, thread_id: UUID | None,
                  scope: graph.Scope = graph.DEAL) -> AsyncIterator[str]:  # fmt: skip
    if user.dealer_group_id is None:
        raise ValidationFailed("The assistant needs a user that belongs to a dealer group.")
    group = user.dealer_group_id
    settings = get_settings()
    ex = graph.Exchange()
    async with tenant_session(group, role="assistant") as ro:
        async for event in graph.answer(question, Ctx(ro, user, deal_number), graph.backend_from_settings(),
                                        mode=settings.llm_cache_mode, exchange=ex, scope=scope):  # fmt: skip
            yield event.sse()
    if ex.error:  # nothing was answered, so nothing is saved
        return
    async with tenant_session(group) as s:
        thread = await s.get(AssistantThread, thread_id) if thread_id else None
        # A thread id from another user or another assistant starts a new thread instead of joining it.
        if thread is not None and (thread.user_id != user.id or thread.deal_id != deal_uuid):
            thread = None
        if thread is None:
            thread = AssistantThread(
                id=new_id(), dealer_group_id=group, user_id=user.id, deal_id=deal_uuid, title=question[:120]
            )
            s.add(thread)
            await s.flush()
        s.add(AssistantMessage(id=new_id(), thread_id=thread.id, role="user", content=question))
        for call in ex.tool_calls:
            s.add(AssistantMessage(id=new_id(), thread_id=thread.id, role="tool", tool_name=call["name"],
                                   tool_args=call["args"], tool_result_summary={"chars": call["chars"]}))  # fmt: skip
        s.add(AssistantMessage(id=new_id(), thread_id=thread.id, role="assistant", content=ex.text, model=ex.model,
                               input_tokens=ex.input_tokens, output_tokens=ex.output_tokens, latency_ms=ex.latency_ms))  # fmt: skip
    yield f'event: saved\ndata: {{"thread_id":"{thread.id}"}}\n\n'


def _sse(gen: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(
        gen, media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.post("/deals/{deal_id}/agent-summary", responses=RESP)
async def agent_summary(deal_id: str, user: User, db: TenantDb) -> StreamingResponse:
    """Streams the case summary: `tool`, `token`, then `done` {model, latency_ms, tools_used, source}."""
    deal_uuid = await _deal_uuid(db, user, deal_id)
    return _sse(_stream(user, deal_id, deal_uuid, graph.SUMMARY_QUESTION, None))


@router.post("/deals/{deal_id}/assistant/messages", responses=RESP)
async def ask(deal_id: str, body: MessageIn, user: User, db: TenantDb) -> StreamingResponse:
    """A follow-up question on the deal, streamed the same way; the exchange is saved to the thread."""
    deal_uuid = await _deal_uuid(db, user, deal_id)
    return _sse(_stream(user, deal_id, deal_uuid, body.message, body.thread_id))


async def _history(db: TenantDb, user: CurrentUser, deal_uuid: UUID | None) -> list[MessageOut]:
    on_deal = AssistantThread.deal_id.is_(None) if deal_uuid is None else AssistantThread.deal_id == deal_uuid
    rows = (await db.execute(select(AssistantMessage, AssistantThread).join(AssistantThread, AssistantThread.id == AssistantMessage.thread_id)
                             .where(on_deal, AssistantThread.user_id == user.id)
                             .order_by(AssistantMessage.created_at))).tuples().all()  # fmt: skip
    if rows is None:
        raise NotFound("No messages.")
    return [MessageOut(id=str(m.id), thread_id=str(t.id), role=m.role, content=m.content, tool_name=m.tool_name, model=m.model,
                       latency_ms=m.latency_ms, created_at=m.created_at) for m, t in rows]  # fmt: skip


@router.get("/deals/{deal_id}/assistant/messages", response_model=list[MessageOut], responses=RESP)
async def history(deal_id: str, user: User, db: TenantDb) -> list[MessageOut]:
    return await _history(db, user, await _deal_uuid(db, user, deal_id))


@router.post("/assistant/messages", responses=RESP)
async def ask_group(body: MessageIn, user: User) -> StreamingResponse:
    """A question about everything the user can see (Ask DealTrace): the queue, rooftops, deals, rules and the law.
    Streams `tool`, `token`, then `done`, like the deal assistant; read-only, it never acts."""
    return _sse(_stream(user, "", None, body.message, body.thread_id, graph.GROUP))


@router.get("/assistant/messages", response_model=list[MessageOut], responses=RESP)
async def group_history(user: User, db: TenantDb) -> list[MessageOut]:
    return await _history(db, user, None)


@router.get("/integrations/status", response_model=IntegrationsOut, responses=RESP)
async def integrations(user: Reader) -> IntegrationsOut:
    """Which outside services are configured. Never returns a key."""
    s = get_settings()
    from app.regwatch import llm

    keys = llm.groq_keys(s)
    active = llm.key_ring(keys).active + 1 if keys else None
    return IntegrationsOut(groq=bool(keys), groq_keys=len(keys), groq_active_key=active, model=s.groq_chat_model,
                           openstates=bool(s.openstates_api_key and s.openstates_api_key.get_secret_value()),
                           regwatch_mode=s.regwatch_mode, llm_cache_mode=s.llm_cache_mode)  # fmt: skip
