"""F&I conversation checker: transcripts of what was said, and the claims found in them.

The audio is never stored, only its SHA-256, so a voice recording does not sit in the database.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-07
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE conversation_recordings (
            id                   uuid PRIMARY KEY,
            dealer_group_id      uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            deal_id              uuid NOT NULL REFERENCES deals (id) ON DELETE CASCADE,
            source               text NOT NULL CHECK (source IN ('audio', 'transcript')),
            status               text NOT NULL CHECK (status IN ('analysed', 'failed')),
            audio_sha256         char(64),
            audio_filename       text,
            duration_s           numeric(10, 2),
            language             text,
            transcript           text NOT NULL,
            transcript_sha256    char(64) NOT NULL,
            speaker_attribution  text NOT NULL CHECK (speaker_attribution IN ('provided', 'model')),
            transcribe_model     text,
            claims_model         text,
            error                text,
            recorded_at          timestamptz,
            created_by           uuid NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            created_at           timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_conversation_recordings_deal ON conversation_recordings (deal_id, created_at DESC);

        CREATE TABLE conversation_claims (
            id               uuid PRIMARY KEY,
            recording_id     uuid NOT NULL REFERENCES conversation_recordings (id) ON DELETE CASCADE,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            claim_type       text NOT NULL,
            speaker          text NOT NULL CHECK (speaker IN ('fi_manager', 'customer', 'unknown')),
            quote            text NOT NULL,
            quote_start      integer,
            subject          text,
            spoken_value     text,
            record_value     text,
            verdict          text NOT NULL CHECK (verdict IN ('contradicted', 'supported', 'unverifiable')),
            severity         text NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
            lane             text NOT NULL CHECK (lane IN ('law', 'policy')),
            label            text NOT NULL,
            rule_key         text,
            citation         text,
            explanation      text NOT NULL,
            evidence         jsonb NOT NULL DEFAULT '{}',
            created_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_conversation_claims_recording ON conversation_claims (recording_id);

        GRANT SELECT, INSERT, UPDATE, DELETE ON conversation_recordings TO dealtrace_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON conversation_claims TO dealtrace_app;
        GRANT SELECT ON conversation_recordings TO dealtrace_assistant;
        GRANT SELECT ON conversation_claims TO dealtrace_assistant;

        ALTER TABLE conversation_recordings ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON conversation_recordings
            USING (dealer_group_id = dealtrace_current_group())
            WITH CHECK (dealer_group_id = dealtrace_current_group());
        ALTER TABLE conversation_claims ENABLE ROW LEVEL SECURITY;
        CREATE POLICY tenant_isolation ON conversation_claims
            USING (dealer_group_id = dealtrace_current_group())
            WITH CHECK (dealer_group_id = dealtrace_current_group());
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE conversation_claims; DROP TABLE conversation_recordings")
