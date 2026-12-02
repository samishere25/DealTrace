"""`dealtrace rules load-gold` (spec 15, phase 6 step 7): gold and policy cards become rule versions.

For each card file: the rule row, a draft version (origin gold, created by the person running the load), the
gold_rule_cards row (review notes kept in `notes`, reviewed_by empty until two people verify the card), its citations
verified against the stored section text, its tests as event fixtures, and the validation runs:

  schema        the card parses against rulecard-v1 (inputs regenerated from the check when they differ)
  quotes        every quote verified (a <<PASTE>> placeholder always fails)
  unit_tests    every fixture through the real projector and evaluator gives its expected result
  impact_replay the card on the latest version of every deal in the database (rule_impact_results; no findings)
  conflict_check same check tree (duplicate) or shared input paths with other live versions (rule_conflicts)

When all of them pass, the state machine moves the version to in_review; otherwise it stays in draft (gold cards are
never rejected automatically). A human approves in a later phase. Loading the same card twice changes nothing.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.eval.models import GoldRuleCard
from app.events.canonical import canonical_hash
from app.events.models import Deal, DealEvent
from app.events.projector import ProjectorEvent
from app.finance.tax import rates_by_dealer_name
from app.regwatch import legal_status
from app.regwatch.ingest import DocDescriptor, Store, ingest
from app.regwatch.models import DocumentSection, DocumentVersion, LegalDocument
from app.regwatch.quote_verifier import VERIFIER_VERSION, verify
from app.regwatch.replay import ensure_sources
from app.regwatch.sources import FetchResult
from app.rules import card_schema as cs
from app.rules import deal_context, gold, versioning
from app.rules.evaluator import EVALUATOR_VERSION, evaluate_card, params_of
from app.rules.models import (
    Rule,
    RuleCitation,
    RuleConflict,
    RuleImpactResult,
    RuleTest,
    RuleValidationRun,
    RuleVersion,
)
from app.tenancy.models import Dealer

log = structlog.get_logger(__name__)
POLICY_EXTERNAL_ID = "DT-POLICY-v1"
POLICY_ADOPTED = date(2026, 1, 1)
POLICY_DOC_LABEL = "Internal best-practice policy " + chr(0x2013) + " not law"
LIVE = ("draft", "in_review", "changes_requested", "approved", "scheduled", "active")


@dataclass
class CardReport:
    rule_key: str
    version_no: int | None = None
    status: str = "skipped"
    quotes_verified: int = 0
    quotes_total: int = 0
    tests_passed: int = 0
    tests_total: int = 0
    would_fire: int = 0
    conflicts: int = 0
    inputs_regenerated: bool = False
    notes: list[str] = field(default_factory=list)


@dataclass
class LoadReport:
    cards: list[CardReport] = field(default_factory=list)
    policy_document: str = ""


# --- the internal policy document ----------------------------------------------------------------


def ensure_policy_document(session: Session, store: Store) -> str:
    raw = gold.POLICY_FILE.read_bytes()
    d = DocDescriptor(
        source_system="internal", jurisdiction="POLICY", instrument_type="internal_policy",
        external_id=POLICY_EXTERNAL_ID, title="DealTrace F&I deal-handling policy, version 1",
        citation="DealTrace policy v1", official_url=None, parse_kind="policy_markdown",
        metadata={"label": POLICY_DOC_LABEL, "path": "docs/policies/DEALTRACE_POLICY_v1.md"},
        initial_status="adopted", initial_effective_on=POLICY_ADOPTED,
    )  # fmt: skip
    fetched = FetchResult(
        "file://docs/policies/DEALTRACE_POLICY_v1.md", 200, raw, "text/markdown", None, None
    )
    out = ingest(session, d, fetched, store=store, embedder=None, is_replay=True)
    return (
        f"{POLICY_EXTERNAL_ID}: {'new version' if out.new_version else 'unchanged'}, {out.sections} sections"
    )


# --- citations -----------------------------------------------------------------------------------


def _document(session: Session, external_id: str) -> LegalDocument | None:
    return (
        session.execute(select(LegalDocument).where(LegalDocument.external_id == external_id))
        .scalars()
        .first()
    )


def _section(session: Session, version: DocumentVersion, ref: str) -> DocumentSection | None:
    return (
        session.execute(
            select(DocumentSection).where(
                DocumentSection.document_version_id == version.id, DocumentSection.section_ref == ref
            )
        )
        .scalars()
        .first()
    )


def add_citations(session: Session, v: RuleVersion, card: cs.RuleCard, report: CardReport) -> bool:
    ok = True
    for c in card.citations:
        report.quotes_total += 1
        doc = _document(session, c.document_external_id)
        version = legal_status.latest_version(session, doc.id) if doc else None
        if doc is None or version is None:
            report.notes.append(
                f"{c.document_external_id} is not stored; run `dealtrace legal load-seed` first"
            )
            ok = False
            continue
        # Stored section refs are the cited form: "§1784.42(a)(5)" for the code, "§3" for the policy.
        section = _section(session, version, c.section_ref.strip())
        check = verify(c.quote, section.text if section else None)
        if section is None:
            report.notes.append(f"{c.section_ref} not found in {c.document_external_id}")
            ok = False
            continue
        session.add(RuleCitation(
            id=new_id(), rule_version_id=v.id, document_version_id=version.id, section_id=section.id,
            quoted_text=c.quote, verification=check.verification, verified_at=clock.now(), verifier_version=VERIFIER_VERSION,
            char_start=section.char_start + check.char_start if check.char_start is not None else None,
            char_end=section.char_start + check.char_end if check.char_end is not None else None,
        ))  # fmt: skip
        if check.verification == "verified":
            report.quotes_verified += 1
        else:
            ok = False
            report.notes.append(f"quote {c.section_ref}: {check.reason}")
    return ok


def effective_from(session: Session, card: cs.RuleCard, today: date) -> date:
    """The date the cited text is in force (the latest of the cited documents' operative dates)."""
    dates = []
    for c in card.citations:
        doc = _document(session, c.document_external_id)
        if doc is not None and doc.operative_on is not None:
            dates.append(doc.operative_on)
    return max(dates) if dates else today


# --- impact replay and conflicts -----------------------------------------------------------------


@dataclass
class DealInput:
    deal_id: UUID
    deal_number: str
    dealer_group_id: UUID
    dealer_state: str
    tax_rate: Decimal
    events: list[ProjectorEvent]


def deals_for_replay(session: Session, deal_ids: set[UUID] | None = None) -> list[DealInput]:
    """Every stored deal with its events (or only deal_ids), as the replay and the benchmark read them."""
    rates = rates_by_dealer_name()
    dealers = {d.id: d for d in session.execute(select(Dealer)).scalars()}
    events: dict[UUID, list[ProjectorEvent]] = defaultdict(list)
    q = select(DealEvent).order_by(DealEvent.deal_id, DealEvent.seq)
    if deal_ids is not None:
        q = q.where(DealEvent.deal_id.in_(deal_ids))
    for e in session.execute(q).scalars():
        events[e.deal_id].append(ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at, str(e.id)))
    out = []
    for deal in session.execute(select(Deal)).scalars():
        dealer = dealers.get(deal.dealer_id)
        if not events.get(deal.id) or dealer is None:
            continue
        out.append(
            DealInput(
                deal.id,
                deal.deal_number,
                deal.dealer_group_id,
                dealer.state_code,
                rates.get(dealer.name, Decimal("0")),
                events[deal.id],
            )
        )
    return out


def impact_replay(session: Session, items: list[tuple[RuleVersion, cs.RuleCard, RuleValidationRun]],
                  deals: list[DealInput]) -> dict[UUID, dict[str, Any]]:  # fmt: skip
    """Each version on the latest version of every deal. Writes rule_impact_results; never creates findings."""
    summary: dict[UUID, dict[str, Any]] = {v.id: {"deals": 0, "fire": 0, "exposure": Decimal("0"), "by_dealer_group": defaultdict(int)}
                                           for v, _, _ in items}  # fmt: skip
    for d in deals:
        ctx, facts = deal_context.build(d.events, dealer_state=d.dealer_state, tax_rate=d.tax_rate)
        for v, card, run in items:
            ctx.params = params_of(card)
            r = evaluate_card(card, ctx, facts)
            in_effect = r.basis_date is not None and v.effective_from <= r.basis_date and (
                v.effective_to is None or r.basis_date < v.effective_to)  # fmt: skip
            session.add(RuleImpactResult(run_id=run.id, deal_id=d.deal_id, dealer_group_id=d.dealer_group_id,
                                         as_of_seq=d.events[-1].seq, result=r.result, in_effect_on_deal_date=in_effect,
                                         evidence={"title": r.title, "exposure": format(r.exposure_usd or Decimal("0"), "f"), "deal_number": d.deal_number,
                                                   "basis_date": r.basis_date.isoformat() if r.basis_date else None}
                                         if r.result == "fire" else None))  # fmt: skip
            s = summary[v.id]
            s["deals"] += 1
            if r.result == "fire" and in_effect:
                s["fire"] += 1
                s["exposure"] += r.exposure_usd or Decimal("0")
                s["by_dealer_group"][str(d.dealer_group_id)] += 1
    session.flush()
    return {k: {**s, "exposure": format(s["exposure"], "f"), "by_dealer_group": dict(s["by_dealer_group"])}
            for k, s in summary.items()}  # fmt: skip


def conflict_check(session: Session, v: RuleVersion, card: cs.RuleCard, run: RuleValidationRun) -> int:
    """Duplicate check trees and shared input paths with every other live version (the NetworkX graph and the
    threshold and contradiction comparisons arrive with the phase 8 validation chain)."""
    mine_hash, mine_inputs = canonical_hash(card.model_dump(mode="json")["check"]), set(card.inputs)
    n = 0
    others = session.execute(select(RuleVersion).where(RuleVersion.status.in_(LIVE), RuleVersion.id != v.id,
                                                       RuleVersion.rule_id != v.rule_id)).scalars()  # fmt: skip
    for o in others:
        other = o.definition
        if canonical_hash(other.get("check")) == mine_hash:
            kind, why = "duplicate", "Same check tree."
        else:
            shared = sorted(mine_inputs & set(other.get("inputs", [])) - {"events.CONTRACT_SIGNED"})
            if not shared:
                continue
            kind, why = "shared_input", f"Both read {', '.join(shared)}."
        session.add(RuleConflict(id=new_id(), run_id=run.id, rule_version_id=v.id, other_rule_version_id=o.id,
                                 conflict_type=kind, explanation=why))  # fmt: skip
        n += 1
    return n


# --- the load ------------------------------------------------------------------------------------


def _run(
    session: Session, v: RuleVersion, kind: str, passed: bool, summary: dict[str, Any]
) -> RuleValidationRun:
    now = clock.now()
    run = RuleValidationRun(id=new_id(), rule_version_id=v.id, kind=kind, status="passed" if passed else "failed",
                            summary=summary, started_at=now, finished_at=now)  # fmt: skip
    session.add(run)
    session.flush()
    return run


def _rule(session: Session, card: cs.RuleCard) -> Rule:
    rule = session.execute(select(Rule).where(Rule.rule_key == card.rule_key)).scalars().first()
    if rule is None:
        rule = Rule(
            id=new_id(),
            rule_key=card.rule_key,
            jurisdiction=card.jurisdiction,
            title=card.title,
            category=card.category,
        )
        session.add(rule)
        session.flush()
    return rule


def _gold_row(session: Session, f: gold.CardFile, loaded_by: UUID) -> None:
    import json

    first = f.card.citations[0]
    row = (
        session.execute(select(GoldRuleCard).where(GoldRuleCard.rule_key == f.card.rule_key))
        .scalars()
        .first()
    )
    notes = json.dumps({"review": f.review, "lane": f.origin_lane, "file": f.path.name}, ensure_ascii=False)
    if row is None:
        session.add(GoldRuleCard(id=new_id(), rule_key=f.card.rule_key, section_ref=first.section_ref,
                                 document_external_id=first.document_external_id, card=f.raw, authored_by=loaded_by,
                                 reviewed_by=None, notes=notes))  # fmt: skip
    else:
        row.card, row.notes, row.section_ref = f.raw, notes, first.section_ref


def load(session: Session, *, loaded_by: UUID, store: Store, today: date | None = None,
         replay_deals: bool = True) -> LoadReport:  # fmt: skip
    """The caller commits. replay_deals=False skips the impact replay (the version then stays in draft)."""
    day = today or clock.now().date()
    ensure_sources(session)
    report = LoadReport(policy_document=ensure_policy_document(session, store))
    created: list[tuple[RuleVersion, gold.CardFile, CardReport, dict[str, bool]]] = []
    for f in gold.load_all():
        r = CardReport(f.card.rule_key, inputs_regenerated=f.inputs_regenerated, notes=list(f.problems))
        report.cards.append(r)
        rule = _rule(session, f.card)
        sha = canonical_hash(f.raw)
        if session.execute(select(RuleVersion.id).where(RuleVersion.rule_id == rule.id,
                                                        RuleVersion.definition_sha256 == sha)).first():  # fmt: skip
            r.notes.append("already loaded; nothing changed")
            continue
        number = (
            session.execute(
                select(func.max(RuleVersion.version_no)).where(RuleVersion.rule_id == rule.id)
            ).scalar()
            or 0
        ) + 1
        v = RuleVersion(id=new_id(), rule_id=rule.id, version_no=number, status="draft", definition=f.raw,
                        definition_sha256=sha, effective_from=effective_from(session, f.card, day), origin="gold",
                        created_by=loaded_by)  # fmt: skip
        session.add(v)
        session.flush()
        r.version_no, r.status = number, "draft"
        _gold_row(session, f, loaded_by)
        quotes_ok = add_citations(session, v, f.card, r)
        runs = gold.run_card(f)
        for t in f.tests:
            session.add(RuleTest(id=new_id(), rule_version_id=v.id, name=t.name, expected=t.expected, origin="gold",
                                 deal_fixture={"given": t.given, "spec": t.spec,
                                               "events": gold.fixture_events(t.spec) if t.spec is not None else []}))  # fmt: skip
        r.tests_total, r.tests_passed = len(runs), sum(1 for x in runs if x.passed)
        tests_ok = r.tests_total == r.tests_passed and not f.problems
        for x in runs:
            if not x.passed:
                r.notes.append(f"test {x.name}: expected {x.expected}, got {x.result}")
        _run(
            session,
            v,
            "schema",
            True,
            {"inputs_regenerated": f.inputs_regenerated, "card_schema": cs.CARD_SCHEMA_VERSION},
        )
        _run(session, v, "quotes", quotes_ok, {"verified": r.quotes_verified, "total": r.quotes_total})
        _run(session, v, "unit_tests", tests_ok, {"passed": r.tests_passed, "total": r.tests_total,
                                                  "evaluator": EVALUATOR_VERSION})  # fmt: skip
        created.append((v, f, r, {"quotes": quotes_ok, "tests": tests_ok}))

    replayed: dict[UUID, dict[str, Any]] = {}
    if replay_deals and created:
        replay_runs = [(v, f.card, _run(session, v, "impact_replay", True, {})) for v, f, _, _ in created]
        replayed = impact_replay(session, replay_runs, deals_for_replay(session))
        for v, _, replay_run in replay_runs:
            replay_run.summary = replayed[v.id]
    for v, f, r, ok in created:
        if v.id in replayed:
            r.would_fire = int(replayed[v.id]["fire"])
        conflict_run = _run(session, v, "conflict_check", True, {})
        r.conflicts = conflict_check(session, v, f.card, conflict_run)
        conflict_run.summary = {"conflicts": r.conflicts}
        summary = versioning.ValidationSummary(
            schema_ok=True, quotes_verified=ok["quotes"],
            fire_tests=sum(1 for t in f.tests if t.expected == "fire"),
            no_fire_tests=sum(1 for t in f.tests if t.expected == "no_fire"),
            tests_passing=ok["tests"], impact_replay_done=v.id in replayed, conflict_check_done=True,
        )  # fmt: skip
        if not summary.problems():
            versioning.transition(
                session, v, versioning.Request(to="in_review", validation=summary, today=day)
            )
            r.status = "in_review"
        else:
            r.notes.extend(summary.problems())
    session.flush()
    return report


def definition_sha(raw: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_hash(raw).encode()).hexdigest()
