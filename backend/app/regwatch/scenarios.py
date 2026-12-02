"""Demo replay scenarios (spec 14.4), run by POST /regwatch/replay as a Celery job.

ca_cars_act          the tracked CARS Act sections (Civ. Code 1784.20-1784.44) arrive again: their level-1 subdivisions
                     are queued for drafting (outbox regwatch.sections_ready), then validation and the Regulatory inbox.
                     With LLM_CACHE_MODE=read the answers come from data/llm_cache, offline.
ftc_cars_withdrawal  FR 2026-02866 has withdrawn the FTC CARS Rule (16 CFR 463). A seeded draft citing the rule is put
                     through validation to in_review; approving it then answers "Cannot activate: cited document is
                     withdrawn".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.events.canonical import canonical_hash
from app.events.models import Outbox
from app.regwatch import legal_status
from app.regwatch.models import DocumentSection, LegalDocument
from app.regwatch.replay import ensure_sources
from app.regwatch.validation import EvalSession, run_chain
from app.rules import card_schema as cs
from app.rules import gold
from app.rules.gold import fixture_events
from app.rules.load_gold import CardReport, add_citations
from app.rules.models import Rule, RuleTest, RuleVersion

Scenario = Literal["ca_cars_act", "ftc_cars_withdrawal"]
FTC_RULE = "FR-2023-27997"
SEEDED_KEY = "FTC.CARS.EXPRESS_CONSENT"
_CARS_DOC = re.compile(r"^CIV-1784\.\d+$")


@dataclass
class ScenarioReport:
    scenario: str
    queued_sections: int = 0
    version_id: UUID | None = None
    status: str | None = None
    notes: list[str] = field(default_factory=list)


def ca_cars_act(session: Session) -> ScenarioReport:
    report = ScenarioReport("ca_cars_act")
    for doc in session.execute(select(LegalDocument)).scalars():
        if not _CARS_DOC.match(doc.external_id):
            continue
        version = legal_status.latest_version(session, doc.id)
        if version is None:
            continue
        ids = [str(s.id) for s in session.execute(select(DocumentSection).where(
            DocumentSection.document_version_id == version.id)).scalars() if s.section_ref.count("(") == 1]  # fmt: skip
        if ids:
            session.add(Outbox(topic="regwatch.sections_ready", payload={
                "document_id": str(doc.id), "document_version_id": str(version.id), "section_ids": ids, "replay": True}))  # fmt: skip
            report.queued_sections += len(ids)
    if not report.queued_sections:
        report.notes.append("No CARS Act sections are stored; run `dealtrace legal load-seed` first.")
    return report


def _quote(text: str, words: int = 14) -> str:
    """The first `words` words of a section, exactly as stored (whitespace kept), so the quote verifies."""
    m = re.match(r"\s*((?:\S+\s+){" + str(words - 1) + r"}\S+)", text)
    return m.group(1) if m else text.strip()


def ftc_cars_withdrawal(session: Session, *, eval_session: EvalSession | None = None) -> ScenarioReport:
    report = ScenarioReport("ftc_cars_withdrawal")
    ensure_sources(session)
    doc = (
        session.execute(select(LegalDocument).where(LegalDocument.external_id == FTC_RULE)).scalars().first()
    )
    version = legal_status.latest_version(session, doc.id) if doc else None
    if doc is None or version is None:
        report.notes.append(f"{FTC_RULE} is not stored; run `dealtrace legal load-seed` first.")
        return report
    report.notes.append(f"{FTC_RULE} is {doc.legal_status}")
    section = next((s for s in session.execute(select(DocumentSection).where(DocumentSection.document_version_id == version.id)
                                               .order_by(DocumentSection.char_start)).scalars()
                    if s.section_ref != "document" and len(s.text.split()) >= 14), None)  # fmt: skip
    if section is None:
        report.notes.append(f"{FTC_RULE} has no section long enough to quote.")
        return report
    base = next(f for f in gold.load_all() if f.card.rule_key == "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED")
    raw: dict[str, Any] = {**base.raw, "rule_key": SEEDED_KEY, "jurisdiction": "US-FED",
                           "title": "Add-on without express consent (FTC CARS Rule)",
                           "summary": "Seeded demo draft that cites the FTC CARS Rule, which has been withdrawn.",
                           "finding": {**base.raw["finding"], "label": cs.LAW_LABEL},
                           "citations": [{"document_external_id": FTC_RULE, "section_ref": section.section_ref,
                                          "quote": _quote(section.text)}]}  # fmt: skip
    card = cs.RuleCard.model_validate(raw)
    rule = session.execute(select(Rule).where(Rule.rule_key == SEEDED_KEY)).scalars().first()
    if rule is None:
        rule = Rule(
            id=new_id(), rule_key=SEEDED_KEY, jurisdiction="US-FED", title=card.title, category=card.category
        )
        session.add(rule)
        session.flush()
    existing = session.execute(select(RuleVersion).where(RuleVersion.rule_id == rule.id)).scalars().first()
    if existing is not None:
        report.version_id, report.status = existing.id, existing.status
        report.notes.append("The seeded draft already exists.")
        return report
    v = RuleVersion(id=new_id(), rule_id=rule.id, version_no=1, status="draft", definition=raw,
                    definition_sha256=canonical_hash(raw), effective_from=clock.now().date(), origin="human")  # fmt: skip
    session.add(v)
    session.flush()
    add_citations(session, v, card, CardReport(SEEDED_KEY))
    for t in base.tests:
        if t.spec is not None and t.expected in ("fire", "no_fire"):
            session.add(RuleTest(id=new_id(), rule_version_id=v.id, name=t.name, expected=t.expected, origin="human",
                                 deal_fixture={"given": t.given, "spec": t.spec, "events": fixture_events(t.spec)}))  # fmt: skip
    session.flush()
    chain = run_chain(session, v.id, replay_deals=True, eval_session=eval_session)
    report.version_id, report.status = v.id, chain.status
    return report


def run(session: Session, scenario: Scenario, *, eval_session: EvalSession | None = None) -> ScenarioReport:
    if scenario == "ca_cars_act":
        return ca_cars_act(session)
    return ftc_cars_withdrawal(session, eval_session=eval_session)
