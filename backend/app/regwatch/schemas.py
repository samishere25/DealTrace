"""RegWatch API shapes (spec 13.2)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class SourceOut(BaseModel):
    id: str
    system: str
    jurisdiction: str
    name: str
    base_url: str
    poll_cron: str | None
    enabled: bool
    last_polled_at: datetime | None
    last_success_at: datetime | None


class DocumentOut(BaseModel):
    id: str
    source_system: str
    jurisdiction: str
    instrument_type: str
    external_id: str
    citation: str | None
    title: str
    official_url: str | None
    legal_status: str
    in_force: bool
    enacted_on: date | None
    operative_on: date | None
    ended_on: date | None
    status_changed_at: datetime | None
    metadata: dict[str, Any]
    next_statuses: list[str] = Field(
        default_factory=list,
        description="Statuses a legal reviewer may move this document to from its current one",
    )


class VersionOut(BaseModel):
    version_no: int
    retrieved_at: datetime
    retrieval_url: str
    content_sha256: str
    mime_type: str
    byte_size: int
    parser_version: str | None
    diff_summary: dict[str, Any] | None
    is_replay: bool
    replayed_source_label: str | None = Field(
        default=None, description="'Replayed source' when loaded by replay mode"
    )


class StatusHistoryOut(BaseModel):
    from_status: str | None
    to_status: str
    effective_on: date
    evidence_version_no: int | None
    recorded_by_type: str
    recorded_at: datetime


class DocumentDetail(DocumentOut):
    versions: list[VersionOut]
    status_history: list[StatusHistoryOut]


class SectionOut(BaseModel):
    id: str
    section_ref: str
    parent_section_id: str | None
    heading: str | None
    text: str
    char_start: int
    char_end: int
    has_embedding: bool


class StatusChangeIn(BaseModel):
    to_status: str
    effective_on: date
    evidence_version_no: int | None = Field(
        default=None,
        ge=1,
        description="A stored version of this document that evidences the change; the latest one when omitted",
    )
    note: str | None = Field(default=None, max_length=1000)


class WatchlistOut(BaseModel):
    id: str
    document_id: str
    document_title: str
    citation: str | None
    instrument_type: str
    reason: str
    relevance_score: float | None
    status: str
    created_at: datetime
    decided_at: datetime | None


class WatchlistPatch(BaseModel):
    status: Literal["acknowledged", "dismissed", "promoted"]


class DemoRunOut(BaseModel):
    """One law section queued for drafting from the Regulatory inbox's demo button."""

    document: str = Field(description="External id, e.g. CIV-2982.12")
    citation: str | None
    title: str
    section_ref: str
    remaining: int = Field(description="Undrafted demo sections left after this one")


class DemoRunLast(BaseModel):
    section_ref: str
    document: str
    queued_at: datetime
    state: Literal["drafting", "waiting", "closed", "decided", "failed"]
    version_id: str | None = None
    rule_key: str | None = None
    rule_title: str | None = None
    reason: str | None = Field(
        default=None, description="Why the checks closed it, e.g. auto:needs_new_check"
    )


class DemoRunStatus(BaseModel):
    remaining: int
    last: DemoRunLast | None = None


class PollQueued(BaseModel):
    source: str
    task_id: str
