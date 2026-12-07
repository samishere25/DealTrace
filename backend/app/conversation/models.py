"""Conversation recordings and the claims found in them (migration 0020). Tenant tables (RLS).

The audio itself is never stored: it is transcribed and dropped, and only its SHA-256 is kept so the same file is
recognised again. A voice recording is personal data and the checker does not need it once the words are out.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import CHAR, ForeignKey, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, CreatedAt, Hash64


class ConversationRecording(Base):
    __tablename__ = "conversation_recordings"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(Text)  # audio | transcript
    status: Mapped[str] = mapped_column(Text)  # analysed | failed
    audio_sha256: Mapped[str | None] = mapped_column(CHAR(64))
    audio_filename: Mapped[str | None] = mapped_column(Text)
    duration_s: Mapped[float | None] = mapped_column(Numeric(10, 2))
    language: Mapped[str | None] = mapped_column(Text)
    transcript: Mapped[str] = mapped_column(Text)
    transcript_sha256: Mapped[Hash64]
    speaker_attribution: Mapped[str] = mapped_column(Text)  # provided | model
    transcribe_model: Mapped[str | None] = mapped_column(Text)
    claims_model: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    recorded_at: Mapped[TZ | None]
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[CreatedAt]


class ConversationClaim(Base):
    """One thing someone said that the deal record can be asked about.

    The model extracts the claim and quotes it; the verdict is decided in code against the stored deal
    (app/conversation/checks.py), so the same words and the same record always give the same answer.
    """

    __tablename__ = "conversation_claims"

    id: Mapped[UUIDPK]
    recording_id: Mapped[UUID] = mapped_column(ForeignKey("conversation_recordings.id", ondelete="CASCADE"))
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    claim_type: Mapped[str] = mapped_column(Text)
    speaker: Mapped[str] = mapped_column(Text)  # fi_manager | customer | unknown
    quote: Mapped[str] = mapped_column(Text)
    quote_start: Mapped[int | None] = mapped_column(Integer)
    subject: Mapped[str | None] = mapped_column(Text)  # the add-on or field the claim is about
    spoken_value: Mapped[str | None] = mapped_column(Text)
    record_value: Mapped[str | None] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(Text)  # contradicted | supported | unverifiable
    severity: Mapped[str] = mapped_column(Text)
    lane: Mapped[str] = mapped_column(Text)  # law | policy
    label: Mapped[str] = mapped_column(Text)
    rule_key: Mapped[str | None] = mapped_column(Text)
    citation: Mapped[str | None] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[CreatedAt]


__all__ = ["ConversationClaim", "ConversationRecording"]
