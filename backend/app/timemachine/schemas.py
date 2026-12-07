"""Shapes for the Law Time Machine. Money goes out as JSON numbers with 2 decimals (app/events/schemas.py)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.events.schemas import MoneyNum

Lane = Literal["law", "policy"]
# How a deal's verdict moved between the baseline rulebook and the chosen date.
Movement = Literal["newly_failing", "no_longer_failing", "unchanged_failing", "unchanged_clear"]


class RulebookStop(BaseModel):
    """One date where the rulebook changes: a slider stop."""

    on: date
    label: str
    rule_keys: list[str]
    kind: Literal["in_force", "retired", "scheduled"]


class TimelineOut(BaseModel):
    earliest_deal: date | None
    latest_deal: date | None
    today: date
    stops: list[RulebookStop]
    min_date: date
    max_date: date


class RuleInForce(BaseModel):
    rule_key: str
    title: str
    lane: Lane
    version_no: int
    status: str
    effective_from: date
    effective_to: date | None
    enabled: bool


class RuleDelta(BaseModel):
    rule_key: str
    title: str
    lane: Lane
    severity: str
    as_of_fires: int
    baseline_fires: int
    delta: int
    as_of_exposure: MoneyNum
    version_no: int
    in_force: bool = Field(description="Whether a version of this rule is in force on the chosen date")


class DealImpact(BaseModel):
    deal_id: str
    deal_number: str
    dealer_name: str
    customer_display: str | None
    contracted_on: date | None
    movement: Movement
    rule_keys: list[str]
    exposure: MoneyNum


class ReplayScope(BaseModel):
    """Which stored deals the replay reads. The sample is deterministic, so moving the slider compares like
    with like: the same deals are scanned on every date."""

    dealer_id: str | None = None
    contracted_from: date | None = None
    contracted_to: date | None = None
    limit: int = Field(default=400, ge=1, le=5000)


class ReplayIn(BaseModel):
    as_of: date
    include_pending: bool = Field(
        default=True,
        description="Count approved and scheduled versions that are dated to be in force on the chosen date",
    )
    scope: ReplayScope = ReplayScope()


class ReplayOut(BaseModel):
    as_of: date
    baseline: Literal["deal_date"] = Field(
        default="deal_date",
        description="What the chosen date is compared against: each deal judged by the rules in force on its own date",
    )
    rulebook: list[RuleInForce]
    scanned_deals: int
    total_deals: int
    as_of_failing_deals: int
    baseline_failing_deals: int
    newly_failing_deals: int
    no_longer_failing_deals: int
    as_of_exposure: MoneyNum
    baseline_exposure: MoneyNum
    exposure_delta: MoneyNum
    by_rule: list[RuleDelta]
    deals: list[DealImpact]
    truncated: bool = Field(description="True when more deals match the scope than were scanned")
    elapsed_ms: int
