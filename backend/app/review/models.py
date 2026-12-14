"""Evaluations, findings, reviews and notifications (spec 7.1, 8.3, 13.4). Tenant tables (RLS)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, CreatedAt, Json, Money

FINDING_LABEL = "Potential violation – human review required"  # noqa: RUF001  (en dash, exactly as the spec)
POLICY_FINDING_LABEL = "Policy check – review recommended"  # noqa: RUF001  (policy lane)
FINDING_LABELS: tuple[str, ...] = (FINDING_LABEL, POLICY_FINDING_LABEL)
FINDING_STATUSES: tuple[str, ...] = (
    "open", "in_review", "auto_resolved", "confirmed", "dismissed", "escalated", "remediated", "accepted",
)  # fmt: skip
REVIEW_DECISIONS: tuple[str, ...] = (
    "confirmed", "dismissed", "needs_info", "escalated", "in_review", "remediated", "accepted",
)  # fmt: skip
LANES: tuple[str, ...] = ("law", "policy")
OPEN_LIKE_STATUSES: tuple[str, ...] = ("open", "in_review", "confirmed", "escalated")
SEVERITIES: tuple[str, ...] = ("low", "medium", "high", "critical")


class Evaluation(Base):
    """Every rule run on a deal version, including passes."""

    __tablename__ = "evaluations"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"))
    deal_seq: Mapped[int] = mapped_column(Integer)
    rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    result: Mapped[str] = mapped_column(Text)
    evidence: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    evaluator_version: Mapped[str] = mapped_column(Text)
    evaluated_at: Mapped[TZ]


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[UUIDPK]
    public_id: Mapped[str] = mapped_column(
        Text, unique=True, server_default=text("('F-' || nextval('finding_public_id_seq'))")
    )
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"))
    rule_id: Mapped[UUID] = mapped_column(ForeignKey("rules.id", ondelete="RESTRICT"))
    rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    rule_key: Mapped[str] = mapped_column(Text)
    lane: Mapped[str] = mapped_column(Text, server_default=text("'law'"))
    title: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    evaluation_id: Mapped[UUID | None] = mapped_column(ForeignKey("evaluations.id", ondelete="RESTRICT"))
    version_from: Mapped[int | None] = mapped_column(Integer)
    version_to: Mapped[int | None] = mapped_column(Integer)
    evidence_viewed_at: Mapped[TZ | None]
    first_seen_seq: Mapped[int] = mapped_column(Integer)
    last_evaluated_seq: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    label: Mapped[str] = mapped_column(Text, server_default=text(f"'{FINDING_LABEL}'"))
    severity: Mapped[str] = mapped_column(Text)
    exposure_usd: Mapped[Money | None]
    priority_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    score_breakdown: Mapped[Json | None]
    reviewer_confirm_prob: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    reviewer_confirm_model_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("ml_models.id", ondelete="RESTRICT")
    )
    assigned_to: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[CreatedAt]
    resolved_at: Mapped[TZ | None]


class FindingReview(Base):
    """Append-only reviewer decisions."""

    __tablename__ = "finding_reviews"

    id: Mapped[UUIDPK]
    finding_id: Mapped[UUID] = mapped_column(ForeignKey("findings.id", ondelete="RESTRICT"))
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    decision: Mapped[str] = mapped_column(Text)
    reason_code: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    # Escalations only: the compliance officer or legal reviewer the finding was sent to (migration 0020).
    escalated_to: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[CreatedAt]


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(Text)
    read_at: Mapped[TZ | None]
    created_at: Mapped[CreatedAt]


__all__ = [
    "FINDING_LABEL", "FINDING_STATUSES", "OPEN_LIKE_STATUSES", "SEVERITIES", "Evaluation", "Finding",
    "FindingReview", "Notification", "datetime",
]  # fmt: skip
