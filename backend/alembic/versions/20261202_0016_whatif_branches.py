"""Saved what-if scenarios ("branches") for the frontend's What-if page, now stored on the server (phase 11 switch-over).

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE whatif_branches (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            deal_id          uuid NOT NULL REFERENCES deals (id) ON DELETE CASCADE,
            name             text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
            base_version     integer NOT NULL,
            params           jsonb NOT NULL DEFAULT '{}',
            created_by       uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_whatif_branches_deal ON whatif_branches (deal_id, created_at);
        GRANT SELECT, INSERT, UPDATE, DELETE ON whatif_branches TO dealtrace_app;
        ALTER TABLE whatif_branches ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON whatif_branches
            USING (dealer_group_id = dealtrace_current_group())
            WITH CHECK (dealer_group_id = dealtrace_current_group());
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE whatif_branches")
