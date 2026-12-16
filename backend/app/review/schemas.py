"""Response shapes for findings, decisions, notifications and the dashboard (frontend/src/types). Money is a JSON
number. `type` is the frontend FindingType where one exists, otherwise the rule key's last part (the frontend union
gains those in phase 11, when its types are generated from OpenAPI)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.events.schemas import DealOut, MoneyNum
from app.tenancy.schemas import DealerOut

FrontendStatus = Literal["Open", "In review", "Escalated", "Resolved", "Dismissed"]
FrontendAction = Literal["approve", "fix_before_funding", "escalate", "dismiss"]


class EvidenceItemOut(BaseModel):
    label: str
    value: str
    event_id: str | None = None


class FindingOut(BaseModel):
    id: str = Field(description="Public id, e.g. F-2291")
    deal_id: str
    type: str
    rule_key: str
    title: str
    explanation: str | None
    severity: Literal["low", "medium", "high", "critical"]
    status: FrontendStatus
    backend_status: str
    detected_at: datetime
    version_from: int
    version_to: int
    rule_id: str | None
    evidence: list[EvidenceItemOut]
    uncertainty: float = Field(description="0 to 1; 1 minus the confidence factor of the priority score")
    refund_exposure: MoneyNum
    customer_exposure: MoneyNum
    assignee_id: str | None
    lane: Literal["law", "policy"]
    label: str
    priority_score: float | None
    score_breakdown: dict[str, object] | None


class FindingListItem(FindingOut):
    dealer_id: str
    dealer_name: str
    customer_display: str
    vehicle_label: str
    deal_status: str


class FindingCounts(BaseModel):
    all: int
    open: int
    in_review: int = Field(description="In review, including escalated findings")
    escalated: int
    resolved: int
    dismissed: int


class FindingList(BaseModel):
    items: list[FindingListItem]
    total: int
    page: int
    page_size: int
    counts: FindingCounts


class RuleOut(BaseModel):
    id: str = Field(description="The rule key, e.g. DT.POLICY.PAYMENT_MASKING")
    name: str
    description: str
    jurisdiction: str
    source: str
    category: str
    effective_from: str
    effective_to: str | None = None
    recorded_at: datetime
    version: str
    severity: Literal["low", "medium", "high", "critical"]
    status: Literal["Active", "Draft"]
    version_status: str = Field(
        default="active",
        description="The shown version's own status: active, approved (waiting for its start date), in_review, "
        "draft, rejected or retired",
    )
    enabled: bool
    lane: Literal["law", "policy"]
    label: str


class DecisionOut(BaseModel):
    finding_id: str
    action: FrontendAction | Literal["remediated", "needs_info", "in_review", "legal_note"]
    decision: str
    reason_code: str | None
    note: str
    actor_id: str
    timestamp: datetime
    escalated_to: str | None = Field(default=None, description="Escalations: id of the person it was sent to")


class UserBrief(BaseModel):
    id: str
    name: str
    role: str
    email: str
    initials: str


class FindingDetail(BaseModel):
    finding: FindingOut
    deal: DealOut
    dealer: DealerOut
    assignee: UserBrief | None
    rule: RuleOut | None
    decisions: list[DecisionOut]
    agent_summary: None = None


class DecisionIn(BaseModel):
    action: FrontendAction | None = Field(default=None, description="Frontend action; mapped to a decision")
    decision: Literal["confirmed", "dismissed", "escalated", "remediated", "accepted", "in_review"] | None = (
        None
    )
    reason_code: (
        Literal["documented_customer_request", "data_error", "rule_not_applicable", "benefit_exists", "other"]
        | None
    ) = None
    note: str = Field(default="", max_length=1000)
    escalate_to: str | None = Field(
        default=None,
        description="Escalations only: id of the compliance officer or legal reviewer it goes to",
    )


class LegalNoteIn(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class AuditEventOut(BaseModel):
    id: str
    timestamp: datetime
    actor_id: str
    action: str
    entity: str
    entity_id: str
    hash: str
    prev_hash: str


class SaveDecisionResult(BaseModel):
    finding: FindingOut
    decision: DecisionOut
    audit_event: AuditEventOut


class NotificationOut(BaseModel):
    id: str
    kind: Literal["finding", "decision", "rule", "report", "system"]
    title: str
    body: str
    created_at: datetime
    read: bool
    href: str


class NotificationPatch(BaseModel):
    read: bool


class DashboardKpis(BaseModel):
    open_findings: int
    high_severity_open: int
    refund_exposure: MoneyNum
    net_refund_exposure: MoneyNum = Decimal("0")
    median_decision_minutes: float
    deals_scanned: int


class DayCount(BaseModel):
    date: str
    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0


class DashboardSummary(BaseModel):
    range: Literal["7d", "30d"]
    dealer_id: str
    as_of: str = Field(description="The last day with deal activity; the range ends here")
    kpis: DashboardKpis
    previous: DashboardKpis
    scanned_series: list[dict[str, object]]
    findings_by_day: list[DayCount]
    findings_by_severity: list[dict[str, object]]
    findings_by_type: list[dict[str, object]]
    exposure_by_dealer: list[dict[str, object]]
    top_deals: list[DealOut]
    scope_dealers: list[str] = Field(
        default_factory=list,
        description="Rooftops the signed-in user can see when that is not the whole group; empty means every rooftop",
    )
