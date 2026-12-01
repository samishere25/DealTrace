"""Synthetic batches, the planted answer key, gold cards and evaluation runs (spec 7.4).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ISSUE_TYPES = (
    "late_add_on", "payment_masking", "rate_after_approval", "missing_reason", "duplicate_coverage",
    "warranty_overlap", "gap_no_benefit", "price_outlier", "missing_disclosure", "fee_after_acceptance",
)  # fmt: skip


def upgrade() -> None:
    issue_types = ", ".join(f"'{t}'" for t in ISSUE_TYPES)
    op.execute(
        f"""
        CREATE TABLE synthetic_batches (
            id                  uuid PRIMARY KEY,
            dealer_group_id     uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            generator_version   text NOT NULL,
            seed                bigint NOT NULL,
            params              jsonb NOT NULL,
            calibration_sha256  char(64) NOT NULL,
            created_at          timestamptz NOT NULL DEFAULT now()
        );

        -- The answer key. Planted issues, hard negatives and noise all live here; kind, variant and
        -- expected_result sit in details (SYNTHETIC_DATA_SPEC 7.1).
        CREATE TABLE injected_issues (
            id                 uuid PRIMARY KEY,
            batch_id           uuid NOT NULL REFERENCES synthetic_batches (id) ON DELETE RESTRICT,
            dealer_group_id    uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            deal_id            uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            issue_type         text NOT NULL CHECK (issue_type IN ({issue_types})),
            expected_rule_key  text,
            details            jsonb NOT NULL DEFAULT '{{}}'
        );
        CREATE INDEX ix_injected_issues_batch ON injected_issues (batch_id);

        CREATE TABLE gold_rule_cards (
            id                    uuid PRIMARY KEY,
            rule_key              text NOT NULL,
            section_ref           text NOT NULL,
            document_external_id  text NOT NULL,
            card                  jsonb NOT NULL,
            authored_by           uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            reviewed_by           uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            notes                 text,
            created_at            timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_gold_rule_cards_two_people CHECK (authored_by <> reviewed_by)
        );

        CREATE TABLE eval_runs (
            id             uuid PRIMARY KEY,
            kind           text NOT NULL CHECK (kind IN ('detector_benchmark', 'rule_draft_vs_gold', 'model_training')),
            dataset_label  text NOT NULL,
            code_version   text,
            params         jsonb NOT NULL DEFAULT '{{}}',
            metrics        jsonb NOT NULL DEFAULT '{{}}',
            created_by     uuid REFERENCES users (id) ON DELETE RESTRICT,
            created_at     timestamptz NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE eval_runs, gold_rule_cards, injected_issues, synthetic_batches")
