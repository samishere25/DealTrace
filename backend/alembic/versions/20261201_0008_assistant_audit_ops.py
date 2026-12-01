"""Assistant threads, audit log and job runs (spec 7.3).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE assistant_threads (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            user_id          uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            deal_id          uuid REFERENCES deals (id) ON DELETE RESTRICT,
            finding_id       uuid REFERENCES findings (id) ON DELETE RESTRICT,
            title            text,
            created_at       timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE assistant_messages (
            id                   uuid PRIMARY KEY,
            thread_id            uuid NOT NULL REFERENCES assistant_threads (id) ON DELETE RESTRICT,
            role                 text NOT NULL CHECK (role IN ('user', 'assistant', 'tool')),
            content              text,
            tool_name            text,
            tool_args            jsonb,
            tool_result_summary  jsonb,
            model                text,
            input_tokens         integer,
            output_tokens        integer,
            latency_ms           integer,
            created_at           timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_assistant_messages_thread ON assistant_messages (thread_id, created_at);

        CREATE TABLE audit_log (
            id               uuid PRIMARY KEY,
            dealer_group_id  uuid REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            at               timestamptz NOT NULL,
            actor_type       text NOT NULL CHECK (actor_type IN ('user', 'system', 'ai')),
            actor_id         text,
            action           text NOT NULL,
            entity_type      text,
            entity_id        uuid,
            before           jsonb,
            after            jsonb,
            request_id       uuid,
            ip               inet,
            prev_hash        char(64) NOT NULL CHECK (prev_hash ~ '^[0-9a-f]{64}$'),
            hash             char(64) NOT NULL UNIQUE CHECK (hash ~ '^[0-9a-f]{64}$')
        );
        CREATE INDEX ix_audit_log_group_at ON audit_log (dealer_group_id, at);
        CREATE TRIGGER trg_audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
            FOR EACH ROW EXECUTE FUNCTION dealtrace_append_only();
        CREATE TRIGGER trg_audit_log_no_truncate BEFORE TRUNCATE ON audit_log
            FOR EACH STATEMENT EXECUTE FUNCTION dealtrace_append_only();

        CREATE TABLE job_runs (
            id              uuid PRIMARY KEY,
            job_name        text NOT NULL,
            celery_task_id  text,
            status          text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
            stats           jsonb,
            error           text,
            started_at      timestamptz NOT NULL,
            finished_at     timestamptz
        );
        CREATE INDEX ix_job_runs_name_started ON job_runs (job_name, started_at);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE job_runs, audit_log, assistant_messages, assistant_threads")
