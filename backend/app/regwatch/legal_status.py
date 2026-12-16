"""The law's own status (spec 8.1). Every change needs a stored document version as evidence, writes
legal_status_history and audit_log, and an illegal transition raises InvalidTransition (HTTP 409).

An amendment does not change status: it creates a new document version with a diff summary."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core import clock
from app.core.db import new_id
from app.core.errors import InvalidTransition
from app.events.models import Outbox
from app.regwatch.models import DocumentVersion, LegalDocument, LegalStatusHistory

NEW = None
TRANSITIONS: dict[str, dict[str | None, set[str]]] = {
    "bill": {NEW: {"introduced", "chaptered"}, "introduced": {"passed", "chaptered", "failed"},
             "passed": {"chaptered", "failed"}},
    "statute_section": {NEW: {"enacted", "operative"}, "enacted": {"operative"}, "operative": {"repealed"}},
    "final_rule": {NEW: {"published"}, "published": {"effective", "stayed", "vacated", "withdrawn"},
                   "stayed": {"vacated", "withdrawn"}, "effective": {"vacated", "withdrawn"}, "vacated": {"withdrawn"}},
    "proposed_rule": {NEW: {"watch"}},
    "notice": {NEW: {"watch"}},
    "enforcement_action": {NEW: {"watch"}},
    "internal_policy": {NEW: {"adopted"}, "adopted": {"withdrawn"}},
}  # fmt: skip
IN_FORCE = {"operative", "effective", "adopted"}
ENDED = {"repealed", "vacated", "withdrawn", "failed"}
# Transitions a person must enter (court decisions and stays are never inferred automatically).
HUMAN_ONLY = {("published", "vacated"), ("stayed", "vacated"), ("effective", "vacated")}


def allowed(instrument_type: str, from_status: str | None, to_status: str) -> bool:
    return to_status in TRANSITIONS.get(instrument_type, {}).get(from_status, set())


@dataclass(frozen=True)
class StatusChange:
    document_id: UUID
    from_status: str | None
    to_status: str
    effective_on: date


def change_status(
    session: Session,
    document: LegalDocument,
    to_status: str,
    *,
    effective_on: date,
    evidence_version_id: UUID,
    recorded_by_type: Literal["system", "user"],
    recorded_by: UUID | None = None,
    initial: bool = False,
    note: str | None = None,
) -> StatusChange:
    from_status = None if initial else document.legal_status
    if not allowed(document.instrument_type, from_status, to_status):
        raise InvalidTransition(
            f"{document.citation or document.external_id}: {from_status or 'new'} -> {to_status} is not allowed "
            f"for a {document.instrument_type.replace('_', ' ')}."
        )
    if recorded_by_type == "system" and (from_status, to_status) in HUMAN_ONLY:
        raise InvalidTransition("Court decisions are entered by a person, not inferred by the system.")
    evidence = session.get(DocumentVersion, evidence_version_id)
    if evidence is None:
        raise InvalidTransition("Every status change needs a stored document version as evidence.")
    now = clock.now()
    session.add(
        LegalStatusHistory(
            id=new_id(), document_id=document.id, from_status=from_status, to_status=to_status,
            effective_on=effective_on, evidence_document_version_id=evidence_version_id,
            recorded_by_type=recorded_by_type, recorded_by=recorded_by, recorded_at=now,
        )
    )  # fmt: skip
    document.legal_status = to_status
    document.status_changed_at = now
    if to_status in IN_FORCE and document.operative_on is None:
        document.operative_on = effective_on
    if to_status in ENDED:
        document.ended_on = effective_on
    session.flush()
    audit.append_sync(
        session,
        audit.AuditEntry(
            action="LEGAL_STATUS_CHANGED", actor_type=recorded_by_type, actor_id=str(recorded_by) if recorded_by else "regwatch",
            entity_type="legal_document", entity_id=document.id,
            before={"legal_status": from_status},
            after={"legal_status": to_status, "effective_on": effective_on.isoformat(), **({"note": note} if note else {})},
        ),
    )  # fmt: skip
    if to_status in ENDED:
        # Phase 8 turns this into rule retirement proposals for rule versions citing the document.
        session.add(Outbox(topic="legal.status_ended", payload={"document_id": str(document.id), "to_status": to_status,
                                                                "effective_on": effective_on.isoformat()}))  # fmt: skip
    return StatusChange(document.id, from_status, to_status, effective_on)


def latest_version(session: Session, document_id: UUID) -> DocumentVersion | None:
    return session.execute(
        select(DocumentVersion)
        .where(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_no.desc())
        .limit(1)
    ).scalar_one_or_none()


def advance_dates(session: Session, today: date | None = None) -> list[StatusChange]:
    """Daily at 00:05 PT: enacted sections whose operative date has come, and published rules whose effective
    date has come. The newest stored version of the document is the evidence."""
    today = today or clock.now().date()
    changes: list[StatusChange] = []
    due = session.execute(
        select(LegalDocument).where(
            LegalDocument.operative_on.is_not(None),
            LegalDocument.operative_on <= today,
            LegalDocument.legal_status.in_(("enacted", "published")),
        )
    ).scalars()
    for doc in due:
        target = "operative" if doc.legal_status == "enacted" else "effective"
        version = latest_version(session, doc.id)
        if version is None or doc.operative_on is None:
            continue
        changes.append(change_status(session, doc, target, effective_on=doc.operative_on,
                                     evidence_version_id=version.id, recorded_by_type="system"))  # fmt: skip
    return changes


def is_withdrawal(title: str, action: str | None, abstract: str | None) -> bool:
    text = " ".join(x for x in (title, action, abstract) if x).lower()
    return "withdraw" in text


def apply_rin_withdrawals(
    session: Session,
    new_doc: LegalDocument,
    new_version: DocumentVersion,
    rins: list[str],
    effective_on: date,
    cfr_parts: list[str] | None = None,
) -> list[StatusChange]:
    """A Federal Register document that states a withdrawal withdraws a tracked final rule it shares a RIN with
    (spec 11.1) or, failing that, a CFR part with; the new document is the evidence. The CFR part is needed in
    practice: FR 2026-02866 withdraws the CARS Rule (16 CFR 463, RIN 3084-AB72) but lists other RINs."""
    parts = set(cfr_parts or [])
    if not rins and not parts:
        return []
    changes = []
    candidates = session.execute(
        select(LegalDocument).where(
            LegalDocument.instrument_type == "final_rule",
            LegalDocument.id != new_doc.id,
            LegalDocument.legal_status.in_(("published", "stayed", "effective", "vacated")),
        )
    ).scalars()
    for doc in candidates:
        meta = doc.metadata_ or {}
        if set(rins) & set(meta.get("rins", [])) or parts & set(meta.get("cfr_parts", [])):
            changes.append(change_status(session, doc, "withdrawn", effective_on=effective_on,
                                         evidence_version_id=new_version.id, recorded_by_type="system"))  # fmt: skip
    return changes
