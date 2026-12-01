"""Evaluations, findings and reviews (spec 7.1, 8.3).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FINDING_LABEL = "Potential violation – human review required"
FINDING_STATUSES = ("open", "in_review", "auto_resolved", "confirmed", "dismissed", "escalated", "remediated")
# Statuses in which a finding is still live for its (deal, rule): a new fire must not open a second one.
OPEN_LIKE = ("open", "in_review", "confirmed", "escalated")


def upgrade() -> None:
    statuses = ", ".join(f"'{s}'" for s in FINDING_STATUSES)
    open_like = ", ".join(f"'{s}'" for s in OPEN_LIKE)
    op.execute(
        f"""
        CREATE TABLE evaluations (
            id                 uuid PRIMARY KEY,
            dealer_group_id    uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            deal_id            uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            deal_seq           integer NOT NULL,
            rule_version_id    uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            result             text NOT NULL CHECK (result IN
                                 ('fire', 'pass', 'not_applicable', 'insufficient_data', 'error')),
            evidence           jsonb NOT NULL DEFAULT '{{}}',
            evaluator_version  text NOT NULL,
            evaluated_at       timestamptz NOT NULL,
            CONSTRAINT uq_evaluations_deal_seq_rule_version UNIQUE (deal_id, deal_seq, rule_version_id)
        );

        CREATE TABLE findings (
            id                         uuid PRIMARY KEY,
            dealer_group_id            uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            deal_id                    uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            rule_id                    uuid NOT NULL REFERENCES rules (id) ON DELETE RESTRICT,
            rule_version_id            uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            first_seen_seq             integer NOT NULL,
            last_evaluated_seq         integer NOT NULL,
            status                     text NOT NULL DEFAULT 'open' CHECK (status IN ({statuses})),
            label                      text NOT NULL DEFAULT '{FINDING_LABEL}' CHECK (label = '{FINDING_LABEL}'),
            severity                   text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
            exposure_usd               numeric(12,2),
            priority_score             numeric(8,4),
            score_breakdown            jsonb,
            reviewer_confirm_prob      numeric(5,4),
            reviewer_confirm_model_id  uuid,
            assigned_to                uuid REFERENCES users (id) ON DELETE RESTRICT,
            created_at                 timestamptz NOT NULL DEFAULT now(),
            updated_at                 timestamptz NOT NULL DEFAULT now(),
            resolved_at                timestamptz
        );
        CREATE UNIQUE INDEX uq_findings_live_deal_rule ON findings (deal_id, rule_id)
            WHERE status IN ({open_like});
        CREATE INDEX ix_findings_group_status ON findings (dealer_group_id, status);

        CREATE TABLE finding_reviews (
            id               uuid PRIMARY KEY,
            finding_id       uuid NOT NULL REFERENCES findings (id) ON DELETE RESTRICT,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            reviewer_id      uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            decision         text NOT NULL CHECK (decision IN ('confirmed', 'dismissed', 'needs_info', 'escalated')),
            reason_code      text CHECK (reason_code IN
                               ('documented_customer_request', 'data_error', 'rule_not_applicable',
                                'benefit_exists', 'other')),
            note             text CHECK (char_length(note) <= 1000),
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_finding_reviews_finding ON finding_reviews (finding_id);
        CREATE TRIGGER trg_finding_reviews_append_only BEFORE UPDATE OR DELETE ON finding_reviews
            FOR EACH ROW EXECUTE FUNCTION dealtrace_append_only();
        CREATE TRIGGER trg_finding_reviews_no_truncate BEFORE TRUNCATE ON finding_reviews
            FOR EACH STATEMENT EXECUTE FUNCTION dealtrace_append_only();
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE finding_reviews, findings, evaluations")
