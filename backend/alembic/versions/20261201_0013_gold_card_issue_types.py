"""Six planted issue types for the gold rule cards (injected_issues.issue_type).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = (
    "late_add_on", "payment_masking", "rate_after_approval", "missing_reason", "duplicate_coverage",
    "warranty_overlap", "gap_no_benefit", "price_outlier", "missing_disclosure", "fee_after_acceptance",
)  # fmt: skip
NEW = (
    "ev_oil_change", "cat_marking_no_converter", "nitrogen_low_purity", "paint_voids_warranty",
    "vsc_void_preexisting", "cancel_notice_missing",
)  # fmt: skip


def _check(types: tuple[str, ...]) -> str:
    return ", ".join(f"'{t}'" for t in types)


def upgrade() -> None:
    op.execute("ALTER TABLE injected_issues DROP CONSTRAINT injected_issues_issue_type_check")
    op.execute(f"ALTER TABLE injected_issues ADD CONSTRAINT injected_issues_issue_type_check CHECK (issue_type IN ({_check(OLD + NEW)}))")


def downgrade() -> None:
    op.execute("ALTER TABLE injected_issues DROP CONSTRAINT injected_issues_issue_type_check")
    op.execute(f"ALTER TABLE injected_issues ADD CONSTRAINT injected_issues_issue_type_check CHECK (issue_type IN ({_check(OLD)}))")
