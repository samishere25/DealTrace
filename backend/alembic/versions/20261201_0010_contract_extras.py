"""Tables and columns required by the API contract (spec 13.4).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE notifications (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            user_id          uuid REFERENCES users (id) ON DELETE RESTRICT,
            kind             text NOT NULL CHECK (kind IN
                               ('finding_new', 'rule_in_review', 'rule_activated', 'watchlist_new', 'job_done')),
            title            text NOT NULL,
            body             text,
            link             text,
            read_at          timestamptz,
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_notifications_user_created ON notifications (dealer_group_id, user_id, created_at);

        CREATE TABLE dealer_group_rule_settings (
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            rule_id          uuid NOT NULL REFERENCES rules (id) ON DELETE RESTRICT,
            enabled          boolean NOT NULL,
            reason           text NOT NULL,
            changed_by       uuid REFERENCES users (id) ON DELETE RESTRICT,
            changed_at       timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (dealer_group_id, rule_id)
        );

        CREATE SEQUENCE finding_public_id_seq;
        ALTER TABLE findings ADD COLUMN public_id text NOT NULL UNIQUE
            DEFAULT ('F-' || nextval('finding_public_id_seq'));
        ALTER SEQUENCE finding_public_id_seq OWNED BY findings.public_id;

        ALTER TABLE deal_versions ADD COLUMN version_no integer NOT NULL;
        ALTER TABLE legal_documents ADD COLUMN metadata jsonb NOT NULL DEFAULT '{}';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE legal_documents DROP COLUMN metadata;
        ALTER TABLE deal_versions DROP COLUMN version_no;
        ALTER TABLE findings DROP COLUMN public_id;
        DROP TABLE dealer_group_rule_settings, notifications;
        """
    )
