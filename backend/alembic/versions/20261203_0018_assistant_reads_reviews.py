"""The read-only assistant role reads finding reviews, so its finding-evidence tool can show recorded decisions.

dealtrace_assistant had SELECT on findings but not on finding_reviews, so the tool failed with "permission denied"
(found on the live stack). SELECT only; RLS keeps it to the caller's dealer group.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-03
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("GRANT SELECT ON finding_reviews TO dealtrace_assistant")


def downgrade() -> None:
    op.execute("REVOKE SELECT ON finding_reviews FROM dealtrace_assistant")
