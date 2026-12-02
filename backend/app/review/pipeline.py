"""Evaluation and findings pipeline (spec 15 phase 7 step 1, 8.3, 12.1).

For a deal at a sequence number: every active rule not paused for its dealer group is evaluated with the rule
version in force on the deal's date_basis date. Each result is stored in evaluations (one row per deal, seq and rule
version). A fire opens a finding when none is live for (deal, rule), or refreshes the live one; a pass or
not_applicable before contract signing auto-resolves a live finding (history kept). Scores follow 12.1 and the deal's
priority_score and open_findings are recomputed. New findings write audit_log, a notification and an outbox row
(finding.opened) for the queue stream.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core import clock
from app.core.db import new_id
from app.events.models import Deal, DealCurrent, DealEvent, Outbox
from app.events.projector import ProjectorEvent
from app.finance.tax import rates_by_dealer_name
from app.ml import registry
from app.ml.features import confirm_row
from app.ml.xgb import ConfirmModel
from app.review import findings as lifecycle
from app.review import scoring
from app.review.models import Evaluation, Finding, Notification
from app.rules import card_schema as cs
from app.rules import deal_context
from app.rules.check_library.context import DealContext
from app.rules.evaluator import EVALUATOR_VERSION, PT, RuleResult, evaluate_card, params_of, select_version
from app.rules.models import Rule, RuleVersion
from app.tenancy.models import Dealer

log = structlog.get_logger(__name__)
TOPIC_FINDING_OPENED = "finding.opened"


@dataclass
class LoadedRule:
    rule: Rule
    versions: list[RuleVersion]  # active and superseded, so older deals keep the version of their day
    cards: dict[UUID, cs.RuleCard] = field(default_factory=dict)

    def card(self, v: RuleVersion) -> cs.RuleCard:
        if v.id not in self.cards:
            self.cards[v.id] = cs.RuleCard.model_validate(v.definition)
        return self.cards[v.id]


@dataclass
class DealOutcome:
    deal_id: UUID
    seq: int
    evaluated: int = 0
    opened: list[str] = field(default_factory=list)
    refreshed: list[str] = field(default_factory=list)
    auto_resolved: list[str] = field(default_factory=list)
    skipped: str | None = None


def _price_percentiles(session: Session, deal_id: UUID) -> dict[str, Decimal]:
    """Product type -> highest price percentile under the active Isolation Forest models (ml.price_outlier paths)."""
    rows = session.execute(text(
        "SELECT s.product_type, max(s.percentile) FROM product_price_scores s JOIN ml_models m ON m.id = s.model_id "
        "AND m.is_active WHERE s.deal_id = :d GROUP BY s.product_type"), {"d": str(deal_id)}).all()  # fmt: skip
    return {r[0]: Decimal(str(r[1])) for r in rows}


def _confirm_model(session: Session) -> ConfirmModel | None:
    """The active reviewer-confirmation model, if one has been trained (a second opinion, never part of the score)."""
    row = registry.active(session, "reviewer_confirm_xgb")
    if row is None:
        return None
    try:
        model = registry.cached(row.id, row.artifact_key, row.artifact_sha256)
    except Exception:
        log.warning("confirm_model_unavailable", model_id=str(row.id))
        return None
    return model if isinstance(model, ConfirmModel) else None


def live_rules(session: Session, dealer_group_id: UUID) -> list[LoadedRule]:
    paused = {r[0] for r in session.execute(text(
        "SELECT rule_id FROM dealer_group_rule_settings WHERE dealer_group_id = :g AND NOT enabled"),
        {"g": str(dealer_group_id)})}  # fmt: skip
    by_rule: dict[UUID, list[RuleVersion]] = defaultdict(list)
    for v in session.execute(
        select(RuleVersion).where(RuleVersion.status.in_(("active", "superseded")))
    ).scalars():
        by_rule[v.rule_id].append(v)
    out = []
    for rule in session.execute(select(Rule).where(Rule.id.in_(list(by_rule)))).scalars():
        if rule.id in paused or not any(v.status == "active" for v in by_rule[rule.id]):
            continue
        out.append(LoadedRule(rule, sorted(by_rule[rule.id], key=lambda v: v.effective_from)))
    return out


def _version_at(ctx: DealContext, seq: int) -> int:
    st = ctx.state_at(seq)
    return int(st.get("version_no", 0)) if st else 0


def _referenced_seqs(evidence: dict[str, Any]) -> list[int]:
    seqs: list[int] = []
    for c in evidence.get("checks", []):
        if c.get("result") is not True:
            continue
        for key in ("anchor",):
            a = c.get(key)
            if isinstance(a, dict) and isinstance(a.get("seq"), int):
                seqs.append(a["seq"])
        if isinstance(c.get("seq"), int):
            seqs.append(c["seq"])
        for e in c.get("events", []) or []:
            if isinstance(e, dict) and isinstance(e.get("seq"), int):
                seqs.append(e["seq"])
    return seqs


def _reason_codes(ctx: DealContext, evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Reason codes recorded on the change events behind a fire: shown to the reviewer and lowering confidence."""
    by_seq = {e.seq: e for e in ctx.events}
    out = []
    for c in evidence.get("checks", []):
        if c.get("result") is not True:
            continue
        seqs = [c["seq"]] if isinstance(c.get("seq"), int) else []
        seqs += [
            e["seq"]
            for e in c.get("events", []) or []
            if isinstance(e, dict) and isinstance(e.get("seq"), int)
        ]
        for s in seqs:
            ev = by_seq.get(s)
            if ev is not None and ev.payload.get("reason_code"):
                out.append({"seq": s, "event_type": ev.type, "reason_code": ev.payload["reason_code"]})
    return out


def _evidence(r: RuleResult, ctx: DealContext, card: cs.RuleCard, v: RuleVersion) -> dict[str, Any]:
    ev = dict(r.evidence)
    ev.update(rule_key=card.rule_key, rule_version_no=v.version_no, basis_date=r.basis_date.isoformat() if r.basis_date else None,
              reason_codes=_reason_codes(ctx, r.evidence), label=card.finding.label)  # fmt: skip
    return ev


def _score(f: Finding, card: cs.RuleCard, contracted: bool) -> None:
    kind = scoring.check_kind_of(cs.uses_benefit(card.check), cs.uses_outlier(card.check))
    score, breakdown = scoring.finding_score(
        severity=f.severity, exposure_usd=f.exposure_usd, check_kind=kind,
        reason_recorded=bool(f.evidence.get("reason_codes")), contracted=contracted,
    )  # fmt: skip
    f.priority_score, f.score_breakdown = score, breakdown


def _public_id(session: Session) -> str:
    return str(session.execute(text("SELECT 'F-' || nextval('finding_public_id_seq')")).scalar_one())


def _audit(
    session: Session, f: Finding, action: str, before: dict[str, Any] | None, after: dict[str, Any]
) -> None:
    audit.append_sync(session, audit.AuditEntry(
        action=action, actor_type="system", actor_id="pipeline", dealer_group_id=f.dealer_group_id,
        entity_type="finding", entity_id=f.id, before=before, after=after))  # fmt: skip


def evaluate_deal(session: Session, deal_id: UUID, seq: int | None = None, *, rules: list[LoadedRule] | None = None,
                  only_if_latest: bool = False) -> DealOutcome:  # fmt: skip
    """Evaluate one deal at `seq` (default its latest event). The caller sets the tenant and commits."""
    deal = session.get(Deal, deal_id)
    if deal is None:
        raise ValueError(f"deal {deal_id} not found")
    current = session.get(DealCurrent, deal_id)
    latest = current.last_seq if current else 0
    at = seq if seq is not None else latest
    outcome = DealOutcome(deal_id, at)
    if only_if_latest and at < latest:
        outcome.skipped = "a later event will evaluate the deal"
        return outcome
    dealer = session.get(Dealer, deal.dealer_id)
    rows = session.execute(select(DealEvent).where(DealEvent.deal_id == deal_id, DealEvent.seq <= at)
                           .order_by(DealEvent.seq)).scalars().all()  # fmt: skip
    if not rows:
        outcome.skipped = "no events"
        return outcome
    events = [ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at, str(e.id)) for e in rows]
    tax = rates_by_dealer_name().get(dealer.name if dealer else "", Decimal("0"))
    percentiles = _price_percentiles(session, deal_id)
    ctx, facts = deal_context.build(events, dealer_state=dealer.state_code if dealer else "CA", tax_rate=tax,
                                    outlier=lambda t: percentiles.get(t))  # fmt: skip
    confirm = _confirm_model(session)
    rule_codes = dict(confirm.rule_codes) if confirm else {}
    contracted = facts.contract_signed_at is not None
    provisional = events[-1].occurred_at.astimezone(PT).date()
    version_now = int(ctx.state.get("version_no", 0))
    now = clock.now()
    live = {f.rule_id: f for f in session.execute(select(Finding).where(
        Finding.deal_id == deal_id, Finding.status.in_(lifecycle.LIVE))).scalars()}  # fmt: skip
    done = {(r[0]) for r in session.execute(select(Evaluation.rule_version_id).where(
        Evaluation.deal_id == deal_id, Evaluation.deal_seq == at))}  # fmt: skip

    for lr in rules if rules is not None else live_rules(session, deal.dealer_group_id):
        probe = lr.card(lr.versions[-1])
        basis: date = facts.basis_date(probe.applies_to.date_basis) or provisional
        v = select_version(lr.versions, basis)
        if v is None:
            continue
        card = lr.card(v)
        ctx.params = params_of(card)
        r = evaluate_card(card, ctx, facts)
        outcome.evaluated += 1
        evidence = _evidence(r, ctx, card, v)
        evaluation = None
        if v.id not in done:
            evaluation = Evaluation(id=new_id(), dealer_group_id=deal.dealer_group_id, deal_id=deal_id, deal_seq=at,
                                    rule_version_id=v.id, result=r.result, evidence=evidence,
                                    evaluator_version=EVALUATOR_VERSION, evaluated_at=now)  # fmt: skip
            session.add(evaluation)
        f = live.get(lr.rule.id)
        if r.result == "fire":
            seqs = _referenced_seqs(r.evidence)
            v_from = min((_version_at(ctx, s) for s in seqs), default=version_now) or version_now
            if f is None:
                f = Finding(id=new_id(), public_id=_public_id(session), dealer_group_id=deal.dealer_group_id, deal_id=deal_id,
                            rule_id=lr.rule.id, rule_version_id=v.id, rule_key=card.rule_key,
                            lane="policy" if card.is_policy else "law", label=card.finding.label, title=r.title or card.title,
                            explanation=r.explanation, evidence=evidence, evaluation_id=evaluation.id if evaluation else None,
                            version_from=v_from, version_to=max(v_from, version_now), first_seen_seq=at,
                            last_evaluated_seq=at, status="open", severity=card.severity, exposure_usd=r.exposure_usd,
                            created_at=now, updated_at=now)  # fmt: skip
                _score(f, card, contracted)
                session.add(f)
                session.flush()
                live[lr.rule.id] = f
                outcome.opened.append(f.public_id)
                _audit(
                    session,
                    f,
                    "FINDING_OPENED",
                    None,
                    {"status": "open", "rule_key": card.rule_key, "seq": at},
                )
                session.add(Notification(id=new_id(), dealer_group_id=deal.dealer_group_id, user_id=None, kind="finding_new",
                                         title=f"{f.public_id} {f.title}", body=card.finding.label,
                                         link=f"/findings/{f.public_id}"))  # fmt: skip
                session.add(Outbox(topic=TOPIC_FINDING_OPENED, dealer_group_id=deal.dealer_group_id,
                                   payload={"finding_id": f.public_id, "deal_id": str(deal_id), "rule_key": card.rule_key}))  # fmt: skip
            else:
                f.rule_version_id, f.title, f.explanation, f.evidence = (
                    v.id,
                    r.title or card.title,
                    r.explanation,
                    evidence,
                )
                f.exposure_usd, f.last_evaluated_seq, f.updated_at = r.exposure_usd, at, now
                f.version_to = max(f.version_to or version_now, version_now)
                if evaluation is not None:
                    f.evaluation_id = evaluation.id
                _score(f, card, contracted)
                outcome.refreshed.append(f.public_id)
        elif (
            f is not None
            and r.result in ("pass", "not_applicable")
            and not contracted
            and lifecycle.can_auto_resolve(f.status)
        ):
            before = f.status
            f.status, f.resolved_at, f.updated_at, f.last_evaluated_seq = "auto_resolved", now, now, at
            del live[lr.rule.id]
            outcome.auto_resolved.append(f.public_id)
            _audit(
                session,
                f,
                "FINDING_AUTO_RESOLVED",
                {"status": before},
                {"status": "auto_resolved", "seq": at},
            )
        elif f is not None:
            f.last_evaluated_seq = at

    if confirm is not None:
        touched = [f for f in live.values() if f.public_id in set(outcome.opened) | set(outcome.refreshed)]
        confirm_rows = [confirm_row(rule_key=f.rule_key, rule_codes=rule_codes, severity=f.severity, exposure=f.exposure_usd,
                            price_percentile=float(max(percentiles.values(), default=Decimal(0))), events=events,
                            state=ctx.state, computed=ctx.computed) for f in touched]  # fmt: skip
        model_row = registry.active(session, "reviewer_confirm_xgb")
        for f, prob in zip(touched, confirm.predict(confirm_rows), strict=True):
            f.reviewer_confirm_prob = Decimal(str(prob))
            f.reviewer_confirm_model_id = model_row.id if model_row else None
    if current is not None:
        scores = [f.priority_score for f in live.values() if f.priority_score is not None]
        current.priority_score = scoring.deal_score(scores)
        current.open_findings = len(live)
    session.flush()
    return outcome
