"""Conversation checker: all-party consent and where in the recording each statement was said.

conversation_recordings.consent_confirmed: the person running the check confirmed every party agreed to be
recorded (California needs all-party consent). New checks must confirm it; rows from before stay false.
conversation_recordings.segments: Whisper's timed segments (start and end seconds, and where each starts in the
transcript), or the [mm:ss] stamps of a pasted transcript. conversation_claims.quote_time_s: when the quoted
statement was said, in seconds from the start of the recording.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE conversation_recordings
            ADD COLUMN consent_confirmed boolean NOT NULL DEFAULT false,
            ADD COLUMN segments jsonb;
        ALTER TABLE conversation_claims ADD COLUMN quote_time_s numeric(10, 2);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE conversation_claims DROP COLUMN quote_time_s;
        ALTER TABLE conversation_recordings DROP COLUMN segments, DROP COLUMN consent_confirmed;
        """
    )
