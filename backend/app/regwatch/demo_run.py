"""Run RegWatch on screen: the next tracked law section that has no AI draft yet goes through the real pipeline.

The button in the Regulatory inbox calls POST /regwatch/demo-run. That queues one `regwatch.sections_ready` outbox
row for one stored section (official text from the replay seed), exactly as a detected change would. The worker
drafts a rule card with the model, runs the validation chain, and the draft appears in the inbox stream. A person
still decides it. Each run takes the next undrafted section, so every run shows a new draft.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.events.models import Outbox
from app.regwatch import legal_status
from app.regwatch.handlers import draftable
from app.regwatch.models import DocumentSection, LegalDocument
from app.rules.models import Rule, RuleCitation, RuleVersion

# Tracked sections the demo walks through, in order: the GAP rules, the CARS Act sections left undrafted, then the
# contract disclosure rules of §2982 as in force from Oct 1, 2026.
DEMO_DOCUMENTS = ("CIV-2982.12", "CIV-1784.43", "CIV-1784.41", "CIV-2982@from-2026-10-01")


@dataclass(frozen=True)
class DemoRun:
    outbox_id: int
    document: str
    citation: str | None
    title: str
    section_ref: str
    remaining: int  # undrafted sections left after this one


def _undrafted(session: Session) -> list[tuple[LegalDocument, DocumentSection]]:
    drafted = exists().where(
        RuleCitation.section_id == DocumentSection.id,
        RuleCitation.rule_version_id == RuleVersion.id,
        RuleVersion.origin == "ai_draft",
    )
    out: list[tuple[LegalDocument, DocumentSection]] = []
    for external_id in DEMO_DOCUMENTS:
        doc = (
            session.execute(select(LegalDocument).where(LegalDocument.external_id == external_id))
            .scalars()
            .first()
        )
        version = legal_status.latest_version(session, doc.id) if doc else None
        if doc is None or version is None:
            continue
        rows = session.execute(
            select(DocumentSection)
            .where(DocumentSection.document_version_id == version.id, ~drafted)
            .order_by(DocumentSection.char_start)
        ).scalars()
        out.extend((doc, s) for s in rows if draftable(s))
    return out


def queue_next(session: Session) -> DemoRun | None:
    """Queue the next undrafted section; None when every demo section already has a draft."""
    todo = _undrafted(session)
    if not todo:
        return None
    doc, section = todo[0]
    row = Outbox(topic="regwatch.sections_ready", payload={
        "document_id": str(doc.id), "document_version_id": str(section.document_version_id),
        "section_ids": [str(section.id)], "replay": True, "demo_run": True})  # fmt: skip
    session.add(row)
    session.flush()
    return DemoRun(outbox_id=row.id, document=doc.external_id, citation=doc.citation, title=doc.title,
                   section_ref=section.section_ref, remaining=len(todo) - 1)  # fmt: skip


def remaining(session: Session) -> int:
    return len(_undrafted(session))


@dataclass(frozen=True)
class LastRun:
    section_ref: str
    document: str
    queued_at: datetime
    state: Literal["drafting", "waiting", "closed", "decided", "failed"]
    version_id: UUID | None = None
    rule_key: str | None = None
    rule_title: str | None = None
    reason: str | None = None


def last_run(session: Session) -> LastRun | None:
    """What became of the latest demo run: still drafting, waiting for a person, closed by the checks, or failed."""
    row = session.execute(
        select(Outbox).where(Outbox.topic == "regwatch.sections_ready", Outbox.payload["demo_run"].astext == "true")
        .order_by(Outbox.id.desc()).limit(1)
    ).scalars().first()  # fmt: skip
    if row is None or not row.payload.get("section_ids"):
        return None
    section = session.get(DocumentSection, UUID(row.payload["section_ids"][0]))
    doc = session.get(LegalDocument, UUID(row.payload["document_id"]))
    if section is None or doc is None:
        return None
    drafting = LastRun(section_ref=section.section_ref, document=doc.external_id, queued_at=row.available_at,
                       state="drafting")  # fmt: skip
    hit = session.execute(
        select(RuleVersion, Rule).join(Rule, Rule.id == RuleVersion.rule_id)
        .join(RuleCitation, RuleCitation.rule_version_id == RuleVersion.id)
        .where(RuleCitation.section_id == section.id, RuleVersion.origin == "ai_draft")
        .order_by(RuleVersion.created_at.desc()).limit(1)
    ).first()  # fmt: skip
    if hit is None:
        if row.processed_at is None:
            return drafting
        return replace(drafting, state="failed", reason=row.last_error or "The model did not return a draft.")
    v, rule = hit
    state: Literal["waiting", "closed", "decided"] = (
        "closed" if v.status == "rejected" else "waiting" if v.status in ("draft", "in_review") else "decided"
    )
    return replace(drafting, state=state, version_id=v.id, rule_key=rule.rule_key, rule_title=rule.title,
                   reason=v.rejected_reason)  # fmt: skip
