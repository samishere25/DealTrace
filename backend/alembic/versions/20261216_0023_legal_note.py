"""finding_reviews records 'legal_note': a legal reviewer's note on a finding escalated to them.

A legal note never changes the finding's status (only a compliance officer decides); it sits in the decision history
and the audit chain like any other review row.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DECISIONS = ("confirmed", "dismissed", "needs_info", "escalated", "in_review", "remediated", "accepted")


def _check(values: Sequence[str]) -> None:
    listed = ", ".join(f"'{v}'" for v in values)
    op.execute("ALTER TABLE finding_reviews DROP CONSTRAINT finding_reviews_decision_check")
    op.execute(f"ALTER TABLE finding_reviews ADD CONSTRAINT finding_reviews_decision_check CHECK (decision IN ({listed}))")


def upgrade() -> None:
    _check((*DECISIONS, "legal_note"))


def downgrade() -> None:
    op.execute("DELETE FROM finding_reviews WHERE decision = 'legal_note'")
    _check(DECISIONS)
