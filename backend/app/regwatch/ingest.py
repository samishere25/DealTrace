"""Ingestion of one official document (spec 11.2):

1. Fetch the raw bytes and compute SHA-256; if it matches the latest version, update last_polled_at and stop.
2. Store the raw file in MinIO and create a document_versions row.
3. Extract text (parse.py), normalised.
4. Split into sections with character offsets (sections.py).
5. Compare with the previous version and store diff_summary.
6. Embed new or changed sections (when a key is set).
7. Apply status changes with this version as evidence.
8. Route: bills, proposed rules, notices and enforcement actions go to the watchlist with a relevance score;
   operative or enacted statute sections and published or effective final rules go to the drafting queue
   (outbox topic regwatch.sections_ready, consumed in phase 8).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.events.models import Outbox
from app.regwatch import legal_status, parse, sections
from app.regwatch.embed import Embedder, embed_sections, relevance
from app.regwatch.models import DocumentSection, DocumentVersion, LegalDocument, LegalSource, WatchlistItem
from app.regwatch.sources import FetchResult

log = structlog.get_logger(__name__)
WATCH_TYPES = {"bill", "proposed_rule", "notice", "enforcement_action"}
DRAFT_STATUSES = {"operative", "enacted", "published", "effective"}
EXTENSIONS = {"text/html": "html", "application/json": "json", "application/pdf": "pdf", "text/plain": "txt",
              "application/xml": "xml", "text/xml": "xml", "text/markdown": "md"}  # fmt: skip

Store = Callable[[str, bytes, str], None]  # (key, data, mime)


@dataclass(frozen=True)
class DocDescriptor:
    source_system: str
    jurisdiction: str
    instrument_type: str
    external_id: str
    title: str
    citation: str | None = None
    official_url: str | None = None
    parse_kind: str = "generic"  # leginfo_section, leginfo_bill, generic
    section_number: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    initial_status: str | None = None
    initial_effective_on: date | None = None
    enacted_on: date | None = None
    operative_on: date | None = None
    enacted_by_external_id: str | None = None


@dataclass
class IngestOutcome:
    document: LegalDocument
    version: DocumentVersion | None
    new_version: bool
    sections: int = 0
    embedded: int = 0
    status_changes: list[legal_status.StatusChange] = field(default_factory=list)
    routed_to: str | None = None


def source_by_system(session: Session, system: str) -> LegalSource:
    src = session.execute(select(LegalSource).where(LegalSource.system == system)).scalars().first()
    if src is None:
        raise LookupError(f"legal source {system!r} is not registered; run `dealtrace legal load-seed` first")
    return src


def _document(session: Session, src: LegalSource, d: DocDescriptor) -> tuple[LegalDocument, bool]:
    doc = session.execute(
        select(LegalDocument).where(
            LegalDocument.source_id == src.id, LegalDocument.external_id == d.external_id
        )
    ).scalar_one_or_none()
    if doc is not None:
        return doc, False
    enacted_by = None
    if d.enacted_by_external_id:
        enacted_by = session.execute(
            select(LegalDocument.id).where(LegalDocument.external_id == d.enacted_by_external_id)
        ).scalar_one_or_none()
    doc = LegalDocument(
        id=new_id(), source_id=src.id, jurisdiction=d.jurisdiction, instrument_type=d.instrument_type,
        external_id=d.external_id, citation=d.citation, title=d.title, official_url=d.official_url,
        legal_status=d.initial_status or "watch", enacted_on=d.enacted_on, operative_on=d.operative_on,
        enacted_by_document_id=enacted_by, metadata_=d.metadata,
    )  # fmt: skip
    session.add(doc)
    session.flush()
    return doc, True


def _diff(previous: list[DocumentSection], current: list[tuple[sections.Section, str]]) -> dict[str, Any]:
    before = {s.section_ref: s.text_sha256 for s in previous}
    after = {sec.ref: hashlib.sha256(text.encode()).hexdigest() for sec, text in current}
    return {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "changed": sorted(r for r in set(after) & set(before) if after[r] != before[r]),
        "previous_sections": len(before),
    }


def ingest(
    session: Session,
    d: DocDescriptor,
    fetched: FetchResult,
    *,
    store: Store,
    embedder: Embedder | None,
    is_replay: bool,
    retrieved_at: datetime | None = None,
    raw_override: bytes | None = None,
) -> IngestOutcome:
    """Run steps 1 to 8 for one document. The caller commits."""
    src = source_by_system(session, d.source_system)
    now = clock.now()
    src.last_polled_at = now
    doc, created = _document(session, src, d)
    raw = raw_override if raw_override is not None else fetched.content
    content_sha = hashlib.sha256(raw).hexdigest()

    # 1. unchanged content never creates a version
    latest = legal_status.latest_version(session, doc.id)
    if fetched.unchanged or (latest is not None and latest.content_sha256 == content_sha):
        src.last_success_at = now
        return IngestOutcome(doc, latest, False)

    # 2. store the raw file and create the version
    ext = EXTENSIONS.get(fetched.mime_type, "bin")
    key = f"docs/{doc.id}/{content_sha}.{ext}"
    store(key, raw, fetched.mime_type)
    # 3. text, 4. sections
    text = parse.extract(raw, fetched.mime_type, kind=d.parse_kind, section=d.section_number)
    if d.parse_kind == "leginfo_section" and d.section_number:
        secs = sections.split_ca_section(d.section_number, text)
    elif d.parse_kind == "policy_markdown":
        secs = sections.split_policy(text)
    else:
        secs = sections.split_federal(text)
    previous = (
        list(session.execute(select(DocumentSection).where(DocumentSection.document_version_id == latest.id)).scalars())
        if latest else []
    )  # fmt: skip
    pairs = [(s, s.text(text)) for s in secs]
    version_no = (
        session.execute(
            select(func.max(DocumentVersion.version_no)).where(DocumentVersion.document_id == doc.id)
        ).scalar()
        or 0
    ) + 1
    version = DocumentVersion(
        id=new_id(), document_id=doc.id, version_no=version_no, retrieved_at=retrieved_at or now,
        retrieval_url=fetched.url, http_etag=fetched.etag, http_last_modified=fetched.last_modified,
        content_sha256=content_sha, storage_key=key, mime_type=fetched.mime_type, byte_size=len(raw),
        extracted_text=text, extracted_text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        parser_version=parse.PARSER_VERSION, diff_summary=_diff(previous, pairs) if latest else None,
        is_replay=is_replay,
    )  # fmt: skip
    session.add(version)
    session.flush()
    rows: dict[str, DocumentSection] = {}
    for sec, sec_text in pairs:
        row = DocumentSection(
            id=new_id(), document_version_id=version.id, section_ref=sec.ref,
            parent_section_id=rows[sec.parent_ref].id if sec.parent_ref in rows else None,
            heading=sec.heading, text=sec_text, char_start=sec.char_start, char_end=sec.char_end,
            text_sha256=hashlib.sha256(sec_text.encode()).hexdigest(), token_count=len(sec_text.split()),
        )  # fmt: skip
        rows[sec.ref] = row
        session.add(row)
    session.flush()
    outcome = IngestOutcome(doc, version, True, sections=len(rows))

    # 5 is the diff above. 6. embed new or changed sections
    if embedder is not None:
        unchanged_refs = set()
        if latest is not None and version.diff_summary:
            unchanged_refs = (
                set(r.section_ref for r in previous)
                - set(version.diff_summary["changed"])
                - set(version.diff_summary["removed"])
            )
        try:
            with session.begin_nested():
                outcome.embedded = embed_sections(
                    session, embedder, [r for ref, r in rows.items() if ref not in unchanged_refs]
                )
        except (
            Exception
        ) as exc:  # the law text is stored either way; `dealtrace regwatch embed` retries later
            log.warning(
                "embedding_skipped", document=d.external_id, error=f"{type(exc).__name__}: {exc}"[:300]
            )
            outcome.embedded = 0

    # 7. status
    if created and d.initial_status:
        outcome.status_changes.append(
            legal_status.change_status(
                session, doc, d.initial_status, effective_on=d.initial_effective_on or now.date(),
                evidence_version_id=version.id, recorded_by_type="system", initial=True,
            )
        )  # fmt: skip
    if d.instrument_type == "final_rule" and legal_status.is_withdrawal(
        d.title, d.metadata.get("action"), d.metadata.get("abstract")
    ):
        eff = d.initial_effective_on or now.date()
        outcome.status_changes += legal_status.apply_rin_withdrawals(
            session, doc, version, d.metadata.get("rins", []), eff, d.metadata.get("cfr_parts", [])
        )

    # 8. route
    if d.instrument_type in WATCH_TYPES:
        score, reason = relevance(f"{d.title}\n{text[:4000]}", embedder)
        session.add(WatchlistItem(id=new_id(), document_id=doc.id, reason=reason, relevance_score=score))
        outcome.routed_to = "watchlist"
    elif doc.legal_status in DRAFT_STATUSES:
        changed = [r for r in rows.values()] if latest is None else [
            rows[ref] for ref in (version.diff_summary or {}).get("added", []) + (version.diff_summary or {}).get("changed", []) if ref in rows
        ]  # fmt: skip
        session.add(Outbox(topic="regwatch.sections_ready", payload={
            "document_id": str(doc.id), "document_version_id": str(version.id),
            "section_ids": [str(r.id) for r in changed]}))  # fmt: skip
        outcome.routed_to = "drafting"
    src.last_success_at = now
    session.flush()
    return outcome


def document_id_by_external(session: Session, external_id: str) -> UUID | None:
    return session.execute(
        select(LegalDocument.id).where(LegalDocument.external_id == external_id)
    ).scalar_one_or_none()
