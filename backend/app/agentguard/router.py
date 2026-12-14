"""POST /agent/precheck (an AI agent, X-API-Key with the precheck:run scope) and POST /agent/demo (a signed-in user
runs the scripted agent through the same check)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agentguard import service
from app.agentguard.schemas import AgentCheckIn, AgentCheckOut, DemoIn, DemoOut
from app.auth.deps import ApiClientPrincipal, CurrentUser, TenantDb, require, require_api_client
from app.auth.permissions import Action
from app.core.db import tenant_session
from app.core.errors import ErrorResponse
from app.events.service import visible_deal

router = APIRouter(tags=["agent guardrail"])
SCOPE = "precheck:run"
Agent = Annotated[ApiClientPrincipal, Depends(require_api_client(SCOPE))]
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}


@router.post("/agent/precheck", response_model=AgentCheckOut, responses=RESP)
async def agent_precheck(body: AgentCheckIn, client: Agent) -> AgentCheckOut:
    """For AI agents, before they offer a menu to a buyer. Header: X-API-Key (scope precheck:run).

    Dry-runs every active rule on the menu (nothing about the deal is stored) and answers block, allow_with_warnings
    or allow, with the cited text of each rule that fired. Each check is logged as AGENT_PRECHECK in the audit chain.
    """
    out: dict[str, AgentCheckOut] = {}

    def run(s: Session) -> None:
        deal = service.find_deal(s, body.deal_id)
        out["r"] = service.check(s, deal, body.menu, f"{body.agent} via {client.name}")

    async with tenant_session(client.dealer_group_id) as db:
        await db.run_sync(run)
    return out["r"]


@router.post("/agent/demo", response_model=DemoOut, responses=RESP)
async def agent_demo(body: DemoIn, user: Reader, db: TenantDb) -> DemoOut:
    """The scripted agent on a deal you can see: it adds an oil-change plan, is blocked, removes it, is allowed."""
    _, deal = await visible_deal(db, user, body.deal_id.strip().upper())
    out: dict[str, DemoOut] = {}

    def run(s: Session) -> None:
        out["r"] = service.demo(s, deal)

    await db.run_sync(run)
    return out["r"]
