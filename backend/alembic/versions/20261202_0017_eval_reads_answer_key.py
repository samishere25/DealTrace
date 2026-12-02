"""The evaluation role reads the answer key across dealer groups.

injected_issues, findings and evaluations are tenant tables (RLS by dealer_group_id). The detector benchmark, the
reviewer-confirm model and the validation chain's benchmark read them through dealtrace_eval in a session without a
dealer group, so they saw no rows. dealtrace_eval only runs in background evaluation jobs (never behind an API request)
and already holds SELECT on exactly these three tables; this adds a SELECT-only policy for that role. Every other role
keeps tenant isolation.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("injected_issues", "findings", "evaluations")


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"CREATE POLICY eval_reads_all ON {table} FOR SELECT TO dealtrace_eval USING (true)")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY eval_reads_all ON {table}")
