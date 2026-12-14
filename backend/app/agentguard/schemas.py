"""Shapes for POST /agent/precheck (API key) and POST /agent/demo (signed-in user)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.presign.schemas import DraftMenu, Figures

Decision = Literal["block", "allow_with_warnings", "allow"]


class AgentCheckIn(BaseModel):
    deal_id: str = Field(min_length=3, max_length=40, description="The deal number, e.g. DT-20009")
    menu: DraftMenu | None = Field(
        default=None, description="The menu the agent is about to offer; omit for the deal's own"
    )
    agent: str = Field(
        default="agent", min_length=1, max_length=80, description="Which agent is asking (logged)"
    )


class Reason(BaseModel):
    rule_key: str
    level: Literal["red", "amber"]
    title: str
    label: str
    document: str
    section: str
    quote: str = Field(description="The cited text of the law or policy, verbatim")
    suggested_fix: str


class AgentCheckOut(BaseModel):
    decision: Decision = Field(
        description="block on a CARS Act (red) warning, allow_with_warnings on policy (amber)"
    )
    deal_id: str
    status: Literal["red", "amber", "green"]
    reasons: list[Reason]
    figures: Figures
    rules_checked: int
    menu: DraftMenu
    audit_action: str = "AGENT_PRECHECK"
    audit_hash: str = Field(description="The hash-chained audit row that records this check")
    agent: str


class DemoIn(BaseModel):
    deal_id: str = Field(default="DT-20009", min_length=3, max_length=40)


class DemoStep(BaseModel):
    step: int
    actor: Literal["agent", "dealtrace"]
    text: str
    check: AgentCheckOut | None = None


class DemoOut(BaseModel):
    deal_id: str
    agent: str
    steps: list[DemoStep]
