"""Escalations name the reviewer they go to, and that person is notified.

finding_reviews.escalated_to records who an escalation was sent to, next to who sent it (reviewer_id), the note and the
time. Nullable: other decisions, and escalations recorded before this column, have none. The table stays append-only;
adding a column rewrites no rows. Table-level grants already cover the new column. notifications.kind gains
'finding_escalated'.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


KINDS = "'finding_new', 'rule_in_review', 'rule_activated', 'watchlist_new', 'job_done'"


def upgrade() -> None:
    op.execute("ALTER TABLE finding_reviews ADD COLUMN escalated_to uuid REFERENCES users (id) ON DELETE RESTRICT")
    op.execute("ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check")
    op.execute(
        "ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check "
        f"CHECK (kind IN ({KINDS}, 'finding_escalated'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM notifications WHERE kind = 'finding_escalated'")
    op.execute("ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check")
    op.execute(f"ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ({KINDS}))")
    op.execute("ALTER TABLE finding_reviews DROP COLUMN escalated_to")
