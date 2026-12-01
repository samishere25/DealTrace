"""Tenancy and auth (spec 5.1).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE dealer_groups (
            id          uuid PRIMARY KEY,
            name        text NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE dealers (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            name             text NOT NULL,
            state_code       char(2) NOT NULL,
            license_no       text,
            timezone         text NOT NULL DEFAULT 'America/Los_Angeles'
        );
        CREATE INDEX ix_dealers_dealer_group_id ON dealers (dealer_group_id);

        CREATE TABLE users (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            email            citext NOT NULL UNIQUE,
            password_hash    text NOT NULL,
            display_name     text NOT NULL,
            is_active        boolean NOT NULL DEFAULT true,
            last_login_at    timestamptz,
            created_at       timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE user_roles (
            id          uuid PRIMARY KEY,
            user_id     uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            role        text NOT NULL CHECK (role IN
                          ('admin', 'compliance_officer', 'legal_reviewer', 'auditor', 'fi_manager')),
            dealer_id   uuid REFERENCES dealers (id) ON DELETE RESTRICT,
            granted_by  uuid REFERENCES users (id) ON DELETE RESTRICT,
            granted_at  timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_user_roles_user_role_dealer UNIQUE NULLS NOT DISTINCT (user_id, role, dealer_id),
            CONSTRAINT ck_user_roles_fi_manager_dealer CHECK (role <> 'fi_manager' OR dealer_id IS NOT NULL)
        );

        CREATE TABLE refresh_tokens (
            id           uuid PRIMARY KEY,
            user_id      uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            token_hash   char(64) NOT NULL UNIQUE,
            expires_at   timestamptz NOT NULL,
            revoked_at   timestamptz,
            replaced_by  uuid REFERENCES refresh_tokens (id) ON DELETE RESTRICT
        );
        CREATE INDEX ix_refresh_tokens_user_id ON refresh_tokens (user_id);

        CREATE TABLE api_clients (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            name             text NOT NULL,
            key_hash         char(64) NOT NULL UNIQUE,
            scopes           text[] NOT NULL DEFAULT '{}',
            revoked_at       timestamptz
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE api_clients, refresh_tokens, user_roles, users, dealers, dealer_groups")
