"""Regulatory intelligence (spec 6.1, 8.1).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGAL_STATUSES = (
    "introduced", "passed", "chaptered", "failed", "enacted", "operative", "repealed",
    "published", "effective", "stayed", "vacated", "withdrawn", "watch",
)  # fmt: skip


def upgrade() -> None:
    statuses = ", ".join(f"'{s}'" for s in LEGAL_STATUSES)
    op.execute(
        f"""
        CREATE TABLE legal_sources (
            id               uuid PRIMARY KEY,
            system           text NOT NULL CHECK (system IN ('ca_leginfo', 'federal_register', 'open_states', 'ftc')),
            jurisdiction     text NOT NULL CHECK (jurisdiction IN ('US-CA', 'US-FED')),
            name             text NOT NULL,
            base_url         text NOT NULL,
            poll_cron        text,
            query            jsonb NOT NULL DEFAULT '{{}}',
            enabled          boolean NOT NULL DEFAULT true,
            last_polled_at   timestamptz,
            last_success_at  timestamptz
        );

        CREATE TABLE legal_documents (
            id                      uuid PRIMARY KEY,
            source_id               uuid NOT NULL REFERENCES legal_sources (id) ON DELETE RESTRICT,
            jurisdiction            text NOT NULL CHECK (jurisdiction IN ('US-CA', 'US-FED')),
            instrument_type         text NOT NULL CHECK (instrument_type IN
                                      ('statute_section', 'bill', 'final_rule', 'proposed_rule', 'notice',
                                       'enforcement_action')),
            external_id             text NOT NULL,
            citation                text,
            title                   text NOT NULL,
            official_url            text,
            legal_status            text NOT NULL CHECK (legal_status IN ({statuses})),
            enacted_on              date,
            operative_on            date,
            ended_on                date,
            enacted_by_document_id  uuid REFERENCES legal_documents (id) ON DELETE RESTRICT,
            status_changed_at       timestamptz,
            created_at              timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_legal_documents_source_external UNIQUE (source_id, external_id)
        );

        CREATE TABLE document_versions (
            id                     uuid PRIMARY KEY,
            document_id            uuid NOT NULL REFERENCES legal_documents (id) ON DELETE RESTRICT,
            version_no             integer NOT NULL,
            retrieved_at           timestamptz NOT NULL,
            retrieval_url          text NOT NULL,
            http_etag              text,
            http_last_modified     text,
            content_sha256         char(64) NOT NULL,
            storage_key            text NOT NULL,
            mime_type              text NOT NULL,
            byte_size              integer NOT NULL,
            extracted_text         text,
            extracted_text_sha256  char(64),
            parser_version         text,
            diff_summary           jsonb,
            is_replay              boolean NOT NULL DEFAULT false,
            CONSTRAINT uq_document_versions_doc_version UNIQUE (document_id, version_no),
            CONSTRAINT uq_document_versions_doc_content UNIQUE (document_id, content_sha256)
        );

        CREATE TABLE legal_status_history (
            id                            uuid PRIMARY KEY,
            document_id                   uuid NOT NULL REFERENCES legal_documents (id) ON DELETE RESTRICT,
            from_status                   text CHECK (from_status IN ({statuses})),
            to_status                     text NOT NULL CHECK (to_status IN ({statuses})),
            effective_on                  date NOT NULL,
            evidence_document_version_id  uuid NOT NULL REFERENCES document_versions (id) ON DELETE RESTRICT,
            recorded_by_type              text NOT NULL CHECK (recorded_by_type IN ('system', 'user')),
            recorded_by                   uuid REFERENCES users (id) ON DELETE RESTRICT,
            recorded_at                   timestamptz NOT NULL
        );
        CREATE INDEX ix_legal_status_history_document ON legal_status_history (document_id);
        CREATE TRIGGER trg_legal_status_history_append_only BEFORE UPDATE OR DELETE ON legal_status_history
            FOR EACH ROW EXECUTE FUNCTION dealtrace_append_only();
        CREATE TRIGGER trg_legal_status_history_no_truncate BEFORE TRUNCATE ON legal_status_history
            FOR EACH STATEMENT EXECUTE FUNCTION dealtrace_append_only();

        CREATE TABLE document_sections (
            id                   uuid PRIMARY KEY,
            document_version_id  uuid NOT NULL REFERENCES document_versions (id) ON DELETE RESTRICT,
            section_ref          text NOT NULL,
            parent_section_id    uuid REFERENCES document_sections (id) ON DELETE RESTRICT,
            heading              text,
            text                 text NOT NULL,
            char_start           integer NOT NULL,
            char_end             integer NOT NULL,
            text_sha256          char(64) NOT NULL,
            token_count          integer,
            embedding            vector(1024),
            embedding_model      text,
            CONSTRAINT uq_document_sections_version_ref UNIQUE (document_version_id, section_ref),
            CONSTRAINT ck_document_sections_offsets CHECK (char_start >= 0 AND char_end >= char_start)
        );
        CREATE INDEX ix_document_sections_embedding ON document_sections
            USING hnsw (embedding vector_cosine_ops);

        CREATE TABLE watchlist_items (
            id               uuid PRIMARY KEY,
            document_id      uuid NOT NULL REFERENCES legal_documents (id) ON DELETE RESTRICT,
            reason           text NOT NULL,
            relevance_score  numeric(5,4),
            status           text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'acknowledged', 'dismissed', 'promoted')),
            decided_by       uuid REFERENCES users (id) ON DELETE RESTRICT,
            decided_at       timestamptz,
            created_at       timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE ai_draft_runs (
            id                   uuid PRIMARY KEY,
            purpose              text NOT NULL CHECK (purpose IN ('rule_draft', 'threshold_suggest', 'test_generation')),
            document_version_id  uuid REFERENCES document_versions (id) ON DELETE RESTRICT,
            section_ids          uuid[] NOT NULL DEFAULT '{{}}',
            model                text NOT NULL,
            prompt_version       text NOT NULL,
            prompt_sha256        char(64) NOT NULL,
            input_sha256         char(64) NOT NULL,
            raw_output           jsonb,
            schema_valid         boolean,
            quotes_verified      boolean,
            cache_hit            boolean NOT NULL DEFAULT false,
            error                text,
            input_tokens         integer,
            output_tokens        integer,
            latency_ms           integer,
            created_at           timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_ai_draft_runs_input_sha256 ON ai_draft_runs (input_sha256);
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TABLE ai_draft_runs, watchlist_items, document_sections, legal_status_history, "
        "document_versions, legal_documents, legal_sources"
    )
