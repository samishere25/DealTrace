"""Synthetic batches, the answer key, gold rule cards and evaluation runs (spec 7.4).

injected_issues is readable only by dealtrace_eval (and written by dealtrace_sim): no detector, model or
assistant can see the answers.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import UUIDPK, Base, CreatedAt, Hash64, Json

ISSUE_TYPES: tuple[str, ...] = (
    "late_add_on", "payment_masking", "rate_after_approval", "missing_reason", "duplicate_coverage",
    "warranty_overlap", "gap_no_benefit", "price_outlier", "missing_disclosure", "fee_after_acceptance",
    "ev_oil_change", "cat_marking_no_converter", "nitrogen_low_purity", "paint_voids_warranty",
    "vsc_void_preexisting", "cancel_notice_missing",
)  # fmt: skip


class SyntheticBatch(Base):
    __tablename__ = "synthetic_batches"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    generator_version: Mapped[str] = mapped_column(Text)
    seed: Mapped[int] = mapped_column(BigInteger)
    params: Mapped[Json]
    calibration_sha256: Mapped[Hash64]
    created_at: Mapped[CreatedAt]


class InjectedIssue(Base):
    __tablename__ = "injected_issues"

    id: Mapped[UUIDPK]
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("synthetic_batches.id", ondelete="RESTRICT"))
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"))
    issue_type: Mapped[str] = mapped_column(Text)
    expected_rule_key: Mapped[str | None] = mapped_column(Text)
    details: Mapped[Json] = mapped_column(server_default=text("'{}'"))


class GoldRuleCard(Base):
    __tablename__ = "gold_rule_cards"

    id: Mapped[UUIDPK]
    rule_key: Mapped[str] = mapped_column(Text)
    section_ref: Mapped[str] = mapped_column(Text)
    document_external_id: Mapped[str] = mapped_column(Text)
    card: Mapped[Json]
    authored_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )  # empty until verified
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[CreatedAt]


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[UUIDPK]
    kind: Mapped[str] = mapped_column(Text)
    dataset_label: Mapped[str] = mapped_column(Text)
    code_version: Mapped[str | None] = mapped_column(Text)
    params: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    metrics: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[CreatedAt]


__all__ = ["ISSUE_TYPES", "EvalRun", "GoldRuleCard", "InjectedIssue", "SyntheticBatch"]
