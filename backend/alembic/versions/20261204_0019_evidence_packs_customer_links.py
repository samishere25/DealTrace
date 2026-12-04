"""Evidence packs (exported, retained 2 years) and customer QR links (random token, 30 days, revocable).

evidence_packs is append-only for the app role, like the other evidence tables: a pack is never edited, a new one is
exported instead. customer_links stores only the SHA-256 of the token (the token itself is shown once, in the QR);
the app role may update only the revocation columns.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-04
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE evidence_packs (
            id                 uuid PRIMARY KEY,
            dealer_group_id    uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            deal_id            uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            bucket             text NOT NULL,
            object_key         text NOT NULL,
            object_version_id  text,
            zip_sha256         char(64) NOT NULL CHECK (zip_sha256 ~ '^[0-9a-f]{64}$'),
            size_bytes         integer NOT NULL CHECK (size_bytes > 0),
            manifest           jsonb NOT NULL,
            head_hash          char(64) NOT NULL,
            merkle_root        char(64),
            retain_until       timestamptz NOT NULL,
            created_by         uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            created_at         timestamptz NOT NULL DEFAULT now(),
            CHECK (retain_until > created_at)
        );
        CREATE INDEX ix_evidence_packs_deal ON evidence_packs (deal_id, created_at);
        GRANT SELECT, INSERT ON evidence_packs TO dealtrace_app;
        ALTER TABLE evidence_packs ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON evidence_packs
            USING (dealer_group_id = dealtrace_current_group())
            WITH CHECK (dealer_group_id = dealtrace_current_group());

        CREATE TABLE customer_links (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            deal_id          uuid NOT NULL REFERENCES deals (id) ON DELETE CASCADE,
            token_sha256     char(64) NOT NULL UNIQUE CHECK (token_sha256 ~ '^[0-9a-f]{64}$'),
            created_by       uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            created_at       timestamptz NOT NULL DEFAULT now(),
            expires_at       timestamptz NOT NULL,
            revoked_at       timestamptz,
            revoked_by       uuid REFERENCES users (id) ON DELETE RESTRICT,
            CHECK (expires_at > created_at),
            CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
        );
        CREATE INDEX ix_customer_links_deal ON customer_links (deal_id, created_at);
        GRANT SELECT, INSERT ON customer_links TO dealtrace_app;
        GRANT UPDATE (revoked_at, revoked_by) ON customer_links TO dealtrace_app;
        ALTER TABLE customer_links ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON customer_links
            USING (dealer_group_id = dealtrace_current_group())
            WITH CHECK (dealer_group_id = dealtrace_current_group());
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE customer_links, evidence_packs")
