"""Extensions and shared SQL functions (spec section 4).

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # vector needs superuser; backend/initdb/00-roles.sh creates all three first, so these are no-ops there.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")

    # The caller's dealer group for row-level security. Unset or empty means no tenant: policies match nothing.
    op.execute(
        """
        CREATE FUNCTION dealtrace_current_group() RETURNS uuid
        LANGUAGE sql STABLE PARALLEL SAFE AS
        $$ SELECT NULLIF(current_setting('app.dealer_group_id', true), '')::uuid $$
        """
    )
    # Append-only guard for deal_events, audit_log, legal_status_history and finding_reviews.
    op.execute(
        """
        CREATE FUNCTION dealtrace_append_only() RETURNS trigger
        LANGUAGE plpgsql AS
        $$ BEGIN
             RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
           END $$
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION dealtrace_append_only()")
    op.execute("DROP FUNCTION dealtrace_current_group()")
    # Extensions stay: they belong to the superuser that created them in initdb.
