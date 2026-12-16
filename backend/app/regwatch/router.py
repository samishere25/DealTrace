"""RegWatch endpoints (spec 13.2): sources, documents with versions and status history, sections with offsets,
manual status changes (legal reviewer), and the watchlist. Global tables: no tenant filter."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.core import clock
from app.core.db import tenant_session
from app.core.errors import ErrorResponse, InvalidTransition, NotFound
from app.regwatch import demo_run, legal_status
from app.regwatch.models import (
    DocumentSection,
    DocumentVersion,
    LegalDocument,
    LegalSource,
    LegalStatusHistory,
    WatchlistItem,
)
from app.regwatch.schemas import (
    DemoRunLast,
    DemoRunOut,
    DemoRunStatus,
    DocumentDetail,
    DocumentOut,
    PollQueued,
    SectionOut,
    SourceOut,
    StatusChangeIn,
    StatusHistoryOut,
    VersionOut,
    WatchlistOut,
    WatchlistPatch,
)

router = APIRouter(prefix="/regwatch", tags=["regwatch"])
ERR: dict[int | str, dict[str, Any]] = {401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}}
NF: dict[int | str, dict[str, Any]] = {**ERR, 404: {"model": ErrorResponse}}
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]


def _doc_out(d: LegalDocument, system: str) -> DocumentOut:
    return DocumentOut(
        id=str(d.id), source_system=system, jurisdiction=d.jurisdiction, instrument_type=d.instrument_type,
        external_id=d.external_id, citation=d.citation, title=d.title, official_url=d.official_url,
        legal_status=d.legal_status, in_force=d.legal_status in legal_status.IN_FORCE, enacted_on=d.enacted_on,
        operative_on=d.operative_on, ended_on=d.ended_on, status_changed_at=d.status_changed_at, metadata=d.metadata_ or {},
        next_statuses=sorted(legal_status.TRANSITIONS.get(d.instrument_type, {}).get(d.legal_status, set())),
    )  # fmt: skip


async def _doc(db: AsyncSession, document_id: UUID) -> tuple[LegalDocument, str]:
    row = (
        await db.execute(
            select(LegalDocument, LegalSource.system).join(LegalSource, LegalSource.id == LegalDocument.source_id)
            .where(LegalDocument.id == document_id)
        )
    ).first()  # fmt: skip
    if row is None:
        raise NotFound("Legal document not found.")
    return row[0], row[1]


@router.get("/sources", response_model=list[SourceOut], responses=ERR)
async def sources(user: Reader, db: TenantDb) -> list[SourceOut]:
    rows = (await db.execute(select(LegalSource).order_by(LegalSource.system))).scalars()
    return [SourceOut(id=str(s.id), system=s.system, jurisdiction=s.jurisdiction, name=s.name, base_url=s.base_url,
                      poll_cron=s.poll_cron, enabled=s.enabled, last_polled_at=s.last_polled_at,
                      last_success_at=s.last_success_at) for s in rows]  # fmt: skip


@router.post(
    "/sources/{source_id}/poll", response_model=PollQueued, status_code=status.HTTP_202_ACCEPTED, responses=NF
)
async def poll_source(
    source_id: UUID, user: Annotated[CurrentUser, Depends(require(Action.ADMINISTER))], db: TenantDb
) -> PollQueued:
    src = await db.get(LegalSource, source_id)
    if src is None:
        raise NotFound("Legal source not found.")
    from app.workers.tasks import regwatch_poll

    result = regwatch_poll.apply_async(args=(src.system,), queue="regwatch")
    return PollQueued(source=src.system, task_id=result.id)


@router.get("/demo-run", response_model=DemoRunStatus, responses=ERR)
async def demo_run_status(user: Reader, db: TenantDb) -> DemoRunStatus:
    """How many tracked law sections the inbox's Run RegWatch button can still draft."""

    def read(s: Session) -> DemoRunStatus:
        last = demo_run.last_run(s)
        return DemoRunStatus(
            remaining=demo_run.remaining(s),
            last=DemoRunLast(
                **{**last.__dict__, "version_id": str(last.version_id) if last.version_id else None}
            )
            if last
            else None,
        )

    return await db.run_sync(read)


@router.post(
    "/demo-run", response_model=DemoRunOut, status_code=status.HTTP_202_ACCEPTED,
    responses={**ERR, 409: {"model": ErrorResponse}},
)  # fmt: skip
async def demo_run_start(
    user: Annotated[CurrentUser, Depends(require(Action.REVIEW_RULE_VERSIONS))],
) -> DemoRunOut:
    """Send the next undrafted tracked law section through RegWatch: the worker drafts a rule card, validates it, and
    the draft appears in the Regulatory inbox for a person to decide."""
    from app.workers.tasks import enqueue_outbox

    async with tenant_session(None) as session:
        run = await session.run_sync(demo_run.queue_next)
    if run is None:
        raise InvalidTransition(
            "Every tracked law section already has a draft. Decide the drafts in the inbox."
        )
    await asyncio.to_thread(enqueue_outbox, run.outbox_id)
    return DemoRunOut(document=run.document, citation=run.citation, title=run.title, section_ref=run.section_ref,
                      remaining=run.remaining)  # fmt: skip


@router.get("/documents", response_model=list[DocumentOut], responses=ERR)
async def documents(
    user: Reader,
    db: TenantDb,
    jurisdiction: str | None = None,
    type: Annotated[str | None, Query(alias="type")] = None,
    status_: Annotated[str | None, Query(alias="status")] = None,
) -> list[DocumentOut]:
    stmt = select(LegalDocument, LegalSource.system).join(
        LegalSource, LegalSource.id == LegalDocument.source_id
    )
    if jurisdiction:
        stmt = stmt.where(LegalDocument.jurisdiction == jurisdiction)
    if type:
        stmt = stmt.where(LegalDocument.instrument_type == type)
    if status_:
        stmt = stmt.where(LegalDocument.legal_status == status_)
    rows = (await db.execute(stmt.order_by(LegalDocument.jurisdiction, LegalDocument.external_id))).all()
    return [_doc_out(d, s) for d, s in rows]


@router.get("/documents/{document_id}", response_model=DocumentDetail, responses=NF)
async def document(document_id: UUID, user: Reader, db: TenantDb) -> DocumentDetail:
    doc, system = await _doc(db, document_id)
    versions = (
        (
            await db.execute(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == doc.id)
                .order_by(DocumentVersion.version_no)
            )
        )
        .scalars()
        .all()
    )
    by_id = {v.id: v.version_no for v in versions}
    history = (
        (
            await db.execute(
                select(LegalStatusHistory)
                .where(LegalStatusHistory.document_id == doc.id)
                .order_by(LegalStatusHistory.recorded_at)
            )
        )
        .scalars()
        .all()
    )
    return DocumentDetail(
        **_doc_out(doc, system).model_dump(),
        versions=[VersionOut(version_no=v.version_no, retrieved_at=v.retrieved_at, retrieval_url=v.retrieval_url,
                             content_sha256=v.content_sha256, mime_type=v.mime_type, byte_size=v.byte_size,
                             parser_version=v.parser_version, diff_summary=v.diff_summary, is_replay=v.is_replay,
                             replayed_source_label="Replayed source" if v.is_replay else None) for v in versions],
        status_history=[StatusHistoryOut(from_status=h.from_status, to_status=h.to_status, effective_on=h.effective_on,
                                         evidence_version_no=by_id.get(h.evidence_document_version_id),
                                         recorded_by_type=h.recorded_by_type, recorded_at=h.recorded_at) for h in history],
    )  # fmt: skip


@router.get(
    "/documents/{document_id}/versions/{version_no}/sections", response_model=list[SectionOut], responses=NF
)
async def sections(document_id: UUID, version_no: int, user: Reader, db: TenantDb) -> list[SectionOut]:
    doc, _ = await _doc(db, document_id)
    version = (
        await db.execute(
            select(DocumentVersion).where(
                DocumentVersion.document_id == doc.id, DocumentVersion.version_no == version_no
            )
        )
    ).scalar_one_or_none()
    if version is None:
        raise NotFound(f"Version {version_no} of this document was not found.")
    rows = (
        await db.execute(
            select(DocumentSection)
            .where(DocumentSection.document_version_id == version.id)
            .order_by(DocumentSection.char_start, DocumentSection.section_ref)
        )
    ).scalars()
    return [SectionOut(id=str(s.id), section_ref=s.section_ref, parent_section_id=str(s.parent_section_id) if s.parent_section_id else None,
                       heading=s.heading, text=s.text, char_start=s.char_start, char_end=s.char_end,
                       has_embedding=s.embedding is not None) for s in rows]  # fmt: skip


@router.post(
    "/documents/{document_id}/status",
    response_model=DocumentOut,
    responses={**NF, 409: {"model": ErrorResponse}},
)
async def change_status(
    document_id: UUID,
    body: StatusChangeIn,
    user: Annotated[CurrentUser, Depends(require(Action.CHANGE_LEGAL_STATUS))],
    db: TenantDb,
) -> DocumentOut:
    """Manual status change (for example a court decision or a withdrawal), with the legal date and a stored evidence
    version (the latest when none is given). An ended law never retires a rule by itself: every rule version citing it
    gets a retirement proposal in the Regulatory inbox for a person to decide."""
    doc, system = await _doc(db, document_id)
    q = select(DocumentVersion).where(DocumentVersion.document_id == doc.id)
    if body.evidence_version_no is None:
        q = q.order_by(DocumentVersion.version_no.desc()).limit(1)
    else:
        q = q.where(DocumentVersion.version_no == body.evidence_version_no)
    version = (await db.execute(q)).scalar_one_or_none()
    if version is None:
        raise InvalidTransition("The evidence version does not exist for this document.")
    note = body.note.strip() if body.note and body.note.strip() else None

    def run(sync: Session) -> None:
        d = sync.get(LegalDocument, doc.id)
        assert d is not None
        legal_status.change_status(sync, d, body.to_status, effective_on=body.effective_on, evidence_version_id=version.id,
                                   recorded_by_type="user", recorded_by=user.id, note=note)  # fmt: skip

    await db.run_sync(run)
    await db.refresh(doc)
    return _doc_out(doc, system)


@router.get("/watchlist", response_model=list[WatchlistOut], responses=ERR)
async def watchlist(
    user: Reader, db: TenantDb, status_: Annotated[str | None, Query(alias="status")] = None
) -> list[WatchlistOut]:
    stmt = select(WatchlistItem, LegalDocument).join(
        LegalDocument, LegalDocument.id == WatchlistItem.document_id
    )
    if status_:
        stmt = stmt.where(WatchlistItem.status == status_)
    rows = (await db.execute(stmt.order_by(WatchlistItem.created_at.desc()))).all()
    return [_watch_out(w, d) for w, d in rows]


def _watch_out(w: WatchlistItem, d: LegalDocument) -> WatchlistOut:
    return WatchlistOut(id=str(w.id), document_id=str(d.id), document_title=d.title, citation=d.citation,
                        instrument_type=d.instrument_type, reason=w.reason,
                        relevance_score=float(w.relevance_score) if w.relevance_score is not None else None,
                        status=w.status, created_at=w.created_at, decided_at=w.decided_at)  # fmt: skip


@router.patch("/watchlist/{item_id}", response_model=WatchlistOut, responses=NF)
async def decide_watchlist(
    item_id: UUID,
    body: WatchlistPatch,
    user: Annotated[CurrentUser, Depends(require(Action.REVIEW_RULE_VERSIONS))],
    db: TenantDb,
) -> WatchlistOut:
    w = await db.get(WatchlistItem, item_id)
    if w is None:
        raise NotFound("Watchlist item not found.")
    w.status, w.decided_by, w.decided_at = body.status, user.id, clock.now()
    d = await db.get(LegalDocument, w.document_id)
    assert d is not None
    return _watch_out(w, d)
