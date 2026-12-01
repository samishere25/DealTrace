"""Rules, validation, impact, suggestions, retirements and the Regulatory inbox view (spec 6.2, 8.2).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE_VERSION_STATUSES = (
    "draft", "in_review", "changes_requested", "approved", "scheduled", "active",
    "superseded", "rejected", "retired",
)  # fmt: skip
EVALUATION_RESULTS = ("fire", "pass", "not_applicable", "insufficient_data", "error")


def upgrade() -> None:
    statuses = ", ".join(f"'{s}'" for s in RULE_VERSION_STATUSES)
    results = ", ".join(f"'{r}'" for r in EVALUATION_RESULTS)
    op.execute(
        rf"""
        CREATE TABLE rules (
            id            uuid PRIMARY KEY,
            rule_key      text NOT NULL UNIQUE CHECK (rule_key ~ '^[A-Z]{{2,3}}\.[A-Z0-9_]+\.[A-Z0-9_]+$'),
            jurisdiction  text NOT NULL,
            title         text NOT NULL,
            category      text NOT NULL CHECK (category IN
                            ('pricing', 'add_on', 'financing', 'disclosure', 'records', 'cancellation'))
        );

        CREATE TABLE rule_versions (
            id                   uuid PRIMARY KEY,
            rule_id              uuid NOT NULL REFERENCES rules (id) ON DELETE RESTRICT,
            version_no           integer NOT NULL,
            status               text NOT NULL DEFAULT 'draft' CHECK (status IN ({statuses})),
            definition           jsonb NOT NULL,
            definition_sha256    char(64) NOT NULL,
            card_schema_version  text NOT NULL DEFAULT 'rulecard-v1',
            effective_from       date NOT NULL,
            effective_to         date,
            origin               text NOT NULL CHECK (origin IN ('ai_draft', 'human', 'gold', 'threshold_change')),
            draft_run_id         uuid REFERENCES ai_draft_runs (id) ON DELETE RESTRICT,
            created_by           uuid REFERENCES users (id) ON DELETE RESTRICT,
            edited_by            uuid[] NOT NULL DEFAULT '{{}}',
            approved_by          uuid REFERENCES users (id) ON DELETE RESTRICT,
            approved_at          timestamptz,
            approval_note        text,
            rejected_by          uuid REFERENCES users (id) ON DELETE RESTRICT,
            rejected_reason      text,
            supersedes_id        uuid REFERENCES rule_versions (id) ON DELETE RESTRICT,
            status_changed_at    timestamptz,
            created_at           timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_rule_versions_rule_version UNIQUE (rule_id, version_no),
            CONSTRAINT ck_rule_versions_approved_by
                CHECK (status NOT IN ('approved', 'scheduled', 'active') OR approved_by IS NOT NULL),
            CONSTRAINT ck_rule_versions_effective_range
                CHECK (effective_to IS NULL OR effective_to > effective_from),
            CONSTRAINT ex_rule_versions_no_overlap EXCLUDE USING gist (
                rule_id WITH =,
                daterange(effective_from, effective_to, '[)') WITH &&
            ) WHERE (status IN ('scheduled', 'active'))
        );

        CREATE FUNCTION dealtrace_rule_definition_frozen() RETURNS trigger
        LANGUAGE plpgsql AS
        $$ BEGIN
             IF (NEW.definition IS DISTINCT FROM OLD.definition
                 OR NEW.definition_sha256 IS DISTINCT FROM OLD.definition_sha256)
                AND OLD.status NOT IN ('draft', 'changes_requested') THEN
               RAISE EXCEPTION 'rule version definition is frozen in status %', OLD.status
                 USING ERRCODE = 'check_violation';
             END IF;
             RETURN NEW;
           END $$;
        CREATE TRIGGER trg_rule_versions_definition_frozen BEFORE UPDATE ON rule_versions
            FOR EACH ROW EXECUTE FUNCTION dealtrace_rule_definition_frozen();

        CREATE TABLE rule_citations (
            id                   uuid PRIMARY KEY,
            rule_version_id      uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            document_version_id  uuid NOT NULL REFERENCES document_versions (id) ON DELETE RESTRICT,
            section_id           uuid NOT NULL REFERENCES document_sections (id) ON DELETE RESTRICT,
            quoted_text          text NOT NULL,
            char_start           integer,
            char_end             integer,
            verification         text NOT NULL DEFAULT 'pending' CHECK (verification IN ('pending', 'verified', 'mismatch')),
            verified_at          timestamptz,
            verifier_version     text
        );
        CREATE INDEX ix_rule_citations_rule_version ON rule_citations (rule_version_id);

        CREATE TABLE rule_tests (
            id               uuid PRIMARY KEY,
            rule_version_id  uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            name             text NOT NULL,
            deal_fixture     jsonb NOT NULL,
            expected         text NOT NULL CHECK (expected IN ('fire', 'no_fire', 'not_applicable')),
            origin           text NOT NULL CHECK (origin IN ('ai', 'human', 'gold'))
        );

        CREATE TABLE rule_validation_runs (
            id               uuid PRIMARY KEY,
            rule_version_id  uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            kind             text NOT NULL CHECK (kind IN
                               ('schema', 'quotes', 'unit_tests', 'impact_replay', 'conflict_check')),
            status           text NOT NULL DEFAULT 'queued' CHECK (status IN
                               ('queued', 'running', 'passed', 'failed', 'error')),
            summary          jsonb,
            celery_task_id   text,
            started_at       timestamptz,
            finished_at      timestamptz
        );

        CREATE TABLE rule_impact_results (
            run_id                  uuid NOT NULL REFERENCES rule_validation_runs (id) ON DELETE RESTRICT,
            deal_id                 uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            dealer_group_id         uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            as_of_seq               integer NOT NULL,
            result                  text NOT NULL CHECK (result IN ({results})),
            in_effect_on_deal_date  boolean NOT NULL,
            evidence                jsonb,
            PRIMARY KEY (run_id, deal_id)
        );

        CREATE TABLE rule_conflicts (
            id                     uuid PRIMARY KEY,
            run_id                 uuid NOT NULL REFERENCES rule_validation_runs (id) ON DELETE RESTRICT,
            rule_version_id        uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            other_rule_version_id  uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            conflict_type          text NOT NULL CHECK (conflict_type IN
                                     ('duplicate', 'contradiction', 'overlapping_threshold', 'shared_input')),
            explanation            text
        );

        CREATE TABLE threshold_suggestions (
            id                         uuid PRIMARY KEY,
            rule_id                    uuid NOT NULL REFERENCES rules (id) ON DELETE RESTRICT,
            base_rule_version_id       uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            parameter                  text NOT NULL,
            current_value              text NOT NULL,
            suggested_value            text NOT NULL,
            stats                      jsonb NOT NULL,
            rationale                  text,
            draft_run_id               uuid REFERENCES ai_draft_runs (id) ON DELETE RESTRICT,
            status                     text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
            decided_by                 uuid REFERENCES users (id) ON DELETE RESTRICT,
            decided_at                 timestamptz,
            resulting_rule_version_id  uuid REFERENCES rule_versions (id) ON DELETE RESTRICT,
            created_at                 timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE rule_retirement_proposals (
            id                     uuid PRIMARY KEY,
            rule_version_id        uuid NOT NULL REFERENCES rule_versions (id) ON DELETE RESTRICT,
            trigger_document_id    uuid NOT NULL REFERENCES legal_documents (id) ON DELETE RESTRICT,
            trigger_status         text NOT NULL,
            proposed_effective_to  date NOT NULL,
            status                 text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
            decided_by             uuid REFERENCES users (id) ON DELETE RESTRICT,
            decided_at             timestamptz,
            created_at             timestamptz NOT NULL DEFAULT now()
        );

        CREATE VIEW v_regulatory_inbox AS
        SELECT * FROM (
            SELECT 'rule_version'::text AS item_type, rv.id AS item_id, r.rule_key, r.title,
                   rv.status, rv.created_at
              FROM rule_versions rv JOIN rules r ON r.id = rv.rule_id
             WHERE rv.status = 'in_review'
            UNION ALL
            SELECT 'threshold_suggestion', ts.id, r.rule_key, r.title || ': ' || ts.parameter,
                   ts.status, ts.created_at
              FROM threshold_suggestions ts JOIN rules r ON r.id = ts.rule_id
             WHERE ts.status = 'pending'
            UNION ALL
            SELECT 'retirement_proposal', p.id, r.rule_key, r.title, p.status, p.created_at
              FROM rule_retirement_proposals p
              JOIN rule_versions rv ON rv.id = p.rule_version_id
              JOIN rules r ON r.id = rv.rule_id
             WHERE p.status = 'pending'
            UNION ALL
            SELECT 'watchlist_item', w.id, NULL, d.title, w.status, w.created_at
              FROM watchlist_items w JOIN legal_documents d ON d.id = w.document_id
             WHERE w.status = 'new'
        ) items
        ORDER BY created_at DESC;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP VIEW v_regulatory_inbox;
        DROP TABLE rule_retirement_proposals, threshold_suggestions, rule_conflicts, rule_impact_results,
                   rule_validation_runs, rule_tests, rule_citations, rule_versions, rules;
        DROP FUNCTION dealtrace_rule_definition_frozen();
        """
    )
