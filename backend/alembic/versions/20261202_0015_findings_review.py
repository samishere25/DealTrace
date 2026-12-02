"""Findings carry what the reviewer reads, and the 'accepted' decision.

* findings gain rule_key, lane (law | policy), title, explanation, evidence (from the evaluation that opened or last
  confirmed them), evaluation_id, version_from / version_to (material versions) and evidence_viewed_at (spec 8.3:
  confirming needs the evidence endpoint to have been called).
* New status and decision 'accepted' (user decision 2026-12-02): the reviewer accepts the deal as it stands and it may
  fund; shown as Resolved, and never counted as confirmed or dismissed by the eval or the feedback loop.
* finding_reviews also records 'in_review' (a reviewer is assigned) and 'remediated' (spec 8.3 transitions).

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = ("open", "in_review", "auto_resolved", "confirmed", "dismissed", "escalated", "remediated")
OLD_DECISIONS = ("confirmed", "dismissed", "needs_info", "escalated")


def _in(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _replace(table: str, column: str, values: Sequence[str]) -> None:
    name = f"{table}_{column}_check"
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} IN ({_in(values)}))")


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE findings
            ADD COLUMN rule_key            text NOT NULL DEFAULT '',
            ADD COLUMN lane                text NOT NULL DEFAULT 'law' CHECK (lane IN ('law', 'policy')),
            ADD COLUMN title               text NOT NULL DEFAULT '',
            ADD COLUMN explanation         text,
            ADD COLUMN evidence            jsonb NOT NULL DEFAULT '{}',
            ADD COLUMN evaluation_id       uuid REFERENCES evaluations (id) ON DELETE RESTRICT,
            ADD COLUMN version_from        integer,
            ADD COLUMN version_to          integer,
            ADD COLUMN evidence_viewed_at  timestamptz;
        ALTER TABLE findings ALTER COLUMN rule_key DROP DEFAULT, ALTER COLUMN title DROP DEFAULT;
        CREATE INDEX ix_findings_deal ON findings (deal_id);
        -- Finding ids start where the prototype's do (F-2291); ids follow the order findings are detected.
        ALTER SEQUENCE finding_public_id_seq RESTART WITH 2291;
        """
    )
    _replace("findings", "status", (*OLD_STATUSES, "accepted"))
    _replace("finding_reviews", "decision", (*OLD_DECISIONS, "in_review", "remediated", "accepted"))


def downgrade() -> None:
    _replace("finding_reviews", "decision", OLD_DECISIONS)
    _replace("findings", "status", OLD_STATUSES)
    op.execute(
        """
        DROP INDEX ix_findings_deal;
        ALTER TABLE findings DROP COLUMN evidence_viewed_at, DROP COLUMN version_to, DROP COLUMN version_from,
            DROP COLUMN evaluation_id, DROP COLUMN evidence, DROP COLUMN explanation, DROP COLUMN title,
            DROP COLUMN lane, DROP COLUMN rule_key;
        """
    )
