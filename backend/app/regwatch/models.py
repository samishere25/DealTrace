"""Regulatory intelligence tables (spec 6.1). Global: no tenant column, no RLS."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import ARRAY, Boolean, Date, ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, CreatedAt, Hash64, Json

LEGAL_STATUSES: tuple[str, ...] = (
    "introduced", "passed", "chaptered", "failed", "enacted", "operative", "repealed",
    "published", "effective", "stayed", "vacated", "withdrawn", "watch", "adopted",
)  # fmt: skip
EMBEDDING_DIM = 1024


class LegalSource(Base):
    __tablename__ = "legal_sources"

    id: Mapped[UUIDPK]
    system: Mapped[str] = mapped_column(Text)
    jurisdiction: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    base_url: Mapped[str] = mapped_column(Text)
    poll_cron: Mapped[str | None] = mapped_column(Text)
    query: Mapped[Json] = mapped_column(server_default=text("'{}'"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_polled_at: Mapped[TZ | None]
    last_success_at: Mapped[TZ | None]


class LegalDocument(Base):
    """One codified section, bill, rule, notice or enforcement action."""

    __tablename__ = "legal_documents"

    id: Mapped[UUIDPK]
    source_id: Mapped[UUID] = mapped_column(ForeignKey("legal_sources.id", ondelete="RESTRICT"))
    jurisdiction: Mapped[str] = mapped_column(Text)
    instrument_type: Mapped[str] = mapped_column(Text)
    external_id: Mapped[str] = mapped_column(Text)
    citation: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    official_url: Mapped[str | None] = mapped_column(Text)
    legal_status: Mapped[str] = mapped_column(Text)
    enacted_on: Mapped[date | None] = mapped_column(Date)
    operative_on: Mapped[date | None] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)
    enacted_by_document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("legal_documents.id", ondelete="RESTRICT")
    )
    status_changed_at: Mapped[TZ | None]
    created_at: Mapped[CreatedAt]
    metadata_: Mapped[Json] = mapped_column("metadata", server_default=text("'{}'"))


class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id: Mapped[UUIDPK]
    document_id: Mapped[UUID] = mapped_column(ForeignKey("legal_documents.id", ondelete="RESTRICT"))
    version_no: Mapped[int] = mapped_column(Integer)
    retrieved_at: Mapped[TZ]
    retrieval_url: Mapped[str] = mapped_column(Text)
    http_etag: Mapped[str | None] = mapped_column(Text)
    http_last_modified: Mapped[str | None] = mapped_column(Text)
    content_sha256: Mapped[Hash64]
    storage_key: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(Text)
    byte_size: Mapped[int] = mapped_column(Integer)
    extracted_text: Mapped[str | None] = mapped_column(Text)
    extracted_text_sha256: Mapped[Hash64 | None]
    parser_version: Mapped[str | None] = mapped_column(Text)
    diff_summary: Mapped[Json | None]
    is_replay: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class LegalStatusHistory(Base):
    """Append-only; every change cites a stored document version as evidence."""

    __tablename__ = "legal_status_history"

    id: Mapped[UUIDPK]
    document_id: Mapped[UUID] = mapped_column(ForeignKey("legal_documents.id", ondelete="RESTRICT"))
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str] = mapped_column(Text)
    effective_on: Mapped[date] = mapped_column(Date)
    evidence_document_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("document_versions.id", ondelete="RESTRICT")
    )
    recorded_by_type: Mapped[str] = mapped_column(Text)
    recorded_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    recorded_at: Mapped[TZ]


class DocumentSection(Base):
    __tablename__ = "document_sections"

    id: Mapped[UUIDPK]
    document_version_id: Mapped[UUID] = mapped_column(ForeignKey("document_versions.id", ondelete="RESTRICT"))
    section_ref: Mapped[str] = mapped_column(Text)
    parent_section_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("document_sections.id", ondelete="RESTRICT")
    )
    heading: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    text_sha256: Mapped[Hash64]
    token_count: Mapped[int | None] = mapped_column(Integer)
    embedding: Mapped[Any | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(Text)


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"

    id: Mapped[UUIDPK]
    document_id: Mapped[UUID] = mapped_column(ForeignKey("legal_documents.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(Text)
    relevance_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    status: Mapped[str] = mapped_column(Text, server_default=text("'new'"))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    decided_at: Mapped[TZ | None]
    created_at: Mapped[CreatedAt]


class AiDraftRun(Base):
    """Provenance of every model call; input_sha256 is the LLM cache key."""

    __tablename__ = "ai_draft_runs"

    id: Mapped[UUIDPK]
    purpose: Mapped[str] = mapped_column(Text)
    document_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("document_versions.id", ondelete="RESTRICT")
    )
    section_ids: Mapped[list[UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)), server_default=text("'{}'"))
    model: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(Text)
    prompt_sha256: Mapped[Hash64]
    input_sha256: Mapped[Hash64]
    raw_output: Mapped[Json | None]
    schema_valid: Mapped[bool | None] = mapped_column(Boolean)
    quotes_verified: Mapped[bool | None] = mapped_column(Boolean)
    cache_hit: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[CreatedAt]


__all__ = [
    "EMBEDDING_DIM", "LEGAL_STATUSES", "AiDraftRun", "DocumentSection", "DocumentVersion", "LegalDocument",
    "LegalSource", "LegalStatusHistory", "WatchlistItem",
]  # fmt: skip
