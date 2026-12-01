"""Rules and everything that validates, tests and governs them (spec 6.2, 8.2, 13.4). Global except
rule_impact_results and dealer_group_rule_settings (tenant tables, RLS)."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import ARRAY, Boolean, Date, ForeignKey, Integer, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, CreatedAt, Hash64, Json

RULE_VERSION_STATUSES: tuple[str, ...] = (
    "draft", "in_review", "changes_requested", "approved", "scheduled", "active",
    "superseded", "rejected", "retired",
)  # fmt: skip
EVALUATION_RESULTS: tuple[str, ...] = ("fire", "pass", "not_applicable", "insufficient_data", "error")


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[UUIDPK]
    rule_key: Mapped[str] = mapped_column(Text, unique=True)
    jurisdiction: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)


class RuleVersion(Base):
    """Definition is frozen outside draft and changes_requested (database trigger)."""

    __tablename__ = "rule_versions"

    id: Mapped[UUIDPK]
    rule_id: Mapped[UUID] = mapped_column(ForeignKey("rules.id", ondelete="RESTRICT"))
    version_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    definition: Mapped[Json]
    definition_sha256: Mapped[Hash64]
    card_schema_version: Mapped[str] = mapped_column(Text, server_default=text("'rulecard-v1'"))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    origin: Mapped[str] = mapped_column(Text)
    draft_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("ai_draft_runs.id", ondelete="RESTRICT"))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    edited_by: Mapped[list[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), server_default=text("'{}'"))
    approved_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_at: Mapped[TZ | None]
    approval_note: Mapped[str | None] = mapped_column(Text)
    rejected_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    rejected_reason: Mapped[str | None] = mapped_column(Text)
    supersedes_id: Mapped[UUID | None] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    status_changed_at: Mapped[TZ | None]
    created_at: Mapped[CreatedAt]


class RuleCitation(Base):
    __tablename__ = "rule_citations"

    id: Mapped[UUIDPK]
    rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    document_version_id: Mapped[UUID] = mapped_column(ForeignKey("document_versions.id", ondelete="RESTRICT"))
    section_id: Mapped[UUID] = mapped_column(ForeignKey("document_sections.id", ondelete="RESTRICT"))
    quoted_text: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    verification: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    verified_at: Mapped[TZ | None]
    verifier_version: Mapped[str | None] = mapped_column(Text)


class RuleTest(Base):
    __tablename__ = "rule_tests"

    id: Mapped[UUIDPK]
    rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(Text)
    deal_fixture: Mapped[Json]
    expected: Mapped[str] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text)


class RuleValidationRun(Base):
    __tablename__ = "rule_validation_runs"

    id: Mapped[UUIDPK]
    rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    summary: Mapped[Json | None]
    celery_task_id: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[TZ | None]
    finished_at: Mapped[TZ | None]


class RuleImpactResult(Base):
    """Simulation only; never a finding. Tenant table (RLS)."""

    __tablename__ = "rule_impact_results"

    run_id: Mapped[UUID] = mapped_column(
        ForeignKey("rule_validation_runs.id", ondelete="RESTRICT"), primary_key=True
    )
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"), primary_key=True)
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    as_of_seq: Mapped[int] = mapped_column(Integer)
    result: Mapped[str] = mapped_column(Text)
    in_effect_on_deal_date: Mapped[bool] = mapped_column(Boolean)
    evidence: Mapped[Json | None]


class RuleConflict(Base):
    __tablename__ = "rule_conflicts"

    id: Mapped[UUIDPK]
    run_id: Mapped[UUID] = mapped_column(ForeignKey("rule_validation_runs.id", ondelete="RESTRICT"))
    rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    other_rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    conflict_type: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)


class ThresholdSuggestion(Base):
    __tablename__ = "threshold_suggestions"

    id: Mapped[UUIDPK]
    rule_id: Mapped[UUID] = mapped_column(ForeignKey("rules.id", ondelete="RESTRICT"))
    base_rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    parameter: Mapped[str] = mapped_column(Text)
    current_value: Mapped[str] = mapped_column(Text)
    suggested_value: Mapped[str] = mapped_column(Text)
    stats: Mapped[Json]
    rationale: Mapped[str | None] = mapped_column(Text)
    draft_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("ai_draft_runs.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    decided_at: Mapped[TZ | None]
    resulting_rule_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("rule_versions.id", ondelete="RESTRICT")
    )
    created_at: Mapped[CreatedAt]


class RuleRetirementProposal(Base):
    __tablename__ = "rule_retirement_proposals"

    id: Mapped[UUIDPK]
    rule_version_id: Mapped[UUID] = mapped_column(ForeignKey("rule_versions.id", ondelete="RESTRICT"))
    trigger_document_id: Mapped[UUID] = mapped_column(ForeignKey("legal_documents.id", ondelete="RESTRICT"))
    trigger_status: Mapped[str] = mapped_column(Text)
    proposed_effective_to: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    decided_at: Mapped[TZ | None]
    created_at: Mapped[CreatedAt]


class DealerGroupRuleSetting(Base):
    """Pause or resume a rule for one dealer group (spec 13.4). Tenant table (RLS)."""

    __tablename__ = "dealer_group_rule_settings"

    dealer_group_id: Mapped[UUID] = mapped_column(
        ForeignKey("dealer_groups.id", ondelete="RESTRICT"), primary_key=True
    )
    rule_id: Mapped[UUID] = mapped_column(ForeignKey("rules.id", ondelete="RESTRICT"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(Text)
    changed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    changed_at: Mapped[CreatedAt]


__all__ = [
    "EVALUATION_RESULTS", "RULE_VERSION_STATUSES", "DealerGroupRuleSetting", "Rule", "RuleCitation",
    "RuleConflict", "RuleImpactResult", "RuleRetirementProposal", "RuleTest", "RuleValidationRun",
    "RuleVersion", "ThresholdSuggestion", "datetime",
]  # fmt: skip
