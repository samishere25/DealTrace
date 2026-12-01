"""Auth support: dealers.city for the frontend Dealer shape, and the API-key lookup function.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # frontend/src/types Dealer has `city`; spec 13 requires responses to match those types.
    op.execute("ALTER TABLE dealers ADD COLUMN city text")

    # api_clients is a tenant table under RLS, but the X-API-Key dependency must find the client before
    # the tenant is known. This function returns only the row whose key hash matches, nothing else.
    op.execute(
        """
        CREATE FUNCTION dealtrace_api_client_by_key(p_key_hash char(64))
        RETURNS TABLE (id uuid, dealer_group_id uuid, name text, scopes text[], revoked_at timestamptz)
        LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = public, pg_temp AS
        $$ SELECT c.id, c.dealer_group_id, c.name, c.scopes, c.revoked_at
             FROM api_clients c WHERE c.key_hash = p_key_hash $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION dealtrace_api_client_by_key(char) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION dealtrace_api_client_by_key(char) TO dealtrace_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION dealtrace_api_client_by_key(char)")
    op.execute("ALTER TABLE dealers DROP COLUMN city")
