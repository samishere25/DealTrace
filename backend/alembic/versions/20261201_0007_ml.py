"""ML model registry and pricing scores (spec 7.2).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE ml_models (
            id               uuid PRIMARY KEY,
            name             text NOT NULL CHECK (name IN ('pricing_outlier_iforest', 'reviewer_confirm_xgb')),
            version          integer NOT NULL,
            product_type     text,
            data_label       text NOT NULL,
            feature_list     text[] NOT NULL,
            params           jsonb NOT NULL DEFAULT '{}',
            metrics          jsonb NOT NULL DEFAULT '{}',
            artifact_key     text NOT NULL,
            artifact_sha256  char(64) NOT NULL,
            is_active        boolean NOT NULL DEFAULT false,
            trained_at       timestamptz NOT NULL
        );
        CREATE UNIQUE INDEX uq_ml_models_active ON ml_models (name, product_type) NULLS NOT DISTINCT
            WHERE is_active;

        CREATE TABLE product_price_scores (
            deal_id          uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            product_id       text NOT NULL,
            model_id         uuid NOT NULL REFERENCES ml_models (id) ON DELETE RESTRICT,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            product_type     text NOT NULL,
            price            numeric(12,2) NOT NULL,
            outlier_score    numeric(8,4) NOT NULL,
            percentile       numeric(5,4) NOT NULL,
            is_outlier       boolean NOT NULL,
            scored_at        timestamptz NOT NULL,
            PRIMARY KEY (deal_id, product_id, model_id)
        );

        ALTER TABLE findings ADD CONSTRAINT fk_findings_reviewer_confirm_model
            FOREIGN KEY (reviewer_confirm_model_id) REFERENCES ml_models (id) ON DELETE RESTRICT;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE findings DROP CONSTRAINT fk_findings_reviewer_confirm_model;
        DROP TABLE product_price_scores, ml_models;
        """
    )
