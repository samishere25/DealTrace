"""False-positive feedback and threshold suggestions (spec 12.2), weekly.

1. For each active rule, reviewer decisions from the last 90 days; data_error dismissals are excluded.
2. False-positive rate = dismissed / (confirmed + dismissed). A rule qualifies with at least 20 decisions and a rate above
   0.35.
3. For each tunable parameter, values on a grid between its min and max are tried on the reviewed deals. The chosen value
   keeps at least 95% of confirmed findings while removing the most dismissed ones. Pure arithmetic.
4. Mistral writes only the plain-English rationale (prompts/threshold_suggest_v1.md). The row is stored as pending.
Accepting a suggestion creates a new draft version with the new value (origin threshold_change), which then goes
through validation and approval like any other draft.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.events.canonical import canonical_hash
from app.events.models import DealEvent
from app.events.projector import ProjectorEvent
from app.regwatch import llm
from app.review.models import Finding, FindingReview
from app.rules import card_schema as cs
from app.rules import deal_context
from app.rules.evaluator import evaluate_card, params_of
from app.rules.models import Rule, RuleCitation, RuleTest, RuleVersion, ThresholdSuggestion

log = structlog.get_logger(__name__)
WINDOW_DAYS, MIN_DECISIONS, MIN_FP_RATE, KEEP_CONFIRMED, GRID = 90, 20, Decimal("0.35"), Decimal("0.95"), 10
PROMPT = "threshold_suggest_v1"


@dataclass(frozen=True)
class Reviewed:
    deal_id: UUID
    confirmed: bool


def fp_rate(confirmed: int, dismissed: int) -> Decimal:
    return Decimal(dismissed) / Decimal(confirmed + dismissed) if confirmed + dismissed else Decimal(0)


def grid(p: cs.Parameter, steps: int = GRID) -> list[Decimal]:
    if p.min is None or p.max is None:
        return []
    lo, hi = Decimal(p.min), Decimal(p.max)
    if p.type in ("int", "days"):
        return [Decimal(v) for v in range(int(lo), int(hi) + 1, max(1, int((hi - lo) / steps) or 1))]
    return [(lo + (hi - lo) * i / steps).quantize(Decimal("0.0001")) for i in range(steps + 1)]


def choose(results: dict[Decimal, tuple[int, int]], confirmed_total: int, current: Decimal) -> Decimal | None:
    """results: value -> (confirmed still firing, dismissed still firing). Keep >= 95% of confirmed, remove the most
    dismissed; ties go to the value closest to the current one."""
    ok = [
        (v, c, d)
        for v, (c, d) in results.items()
        if confirmed_total == 0 or Decimal(c) / confirmed_total >= KEEP_CONFIRMED
    ]
    if not ok:
        return None
    best = min(ok, key=lambda t: (t[2], abs(t[0] - current)))
    baseline = results.get(current)
    if baseline is not None and best[2] >= baseline[1]:
        return None  # nothing improves on the current value
    return best[0]


def _events(session: Session, deal_id: UUID) -> list[ProjectorEvent]:
    rows = (
        session.execute(select(DealEvent).where(DealEvent.deal_id == deal_id).order_by(DealEvent.seq))
        .scalars()
        .all()
    )
    return [ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at, str(e.id)) for e in rows]


def _fires(card: cs.RuleCard, params: dict[str, Any], events: list[ProjectorEvent]) -> bool:
    ctx, facts = deal_context.build(events)
    ctx.params = params
    return evaluate_card(card, ctx, facts).result == "fire"


def _rationale(
    chat: llm.ChatModel | None, mode: llm.CacheMode, model: str, rule: Rule, suggestion: dict[str, Any]
) -> str | None:
    template, _ = llm.prompt(PROMPT)
    user = template.replace("{{rule}}", f"{rule.rule_key}: {rule.title}").replace(
        "{{suggestion}}", json.dumps(suggestion, indent=1)
    )
    try:
        reply, _ = llm.complete(
            chat, model=model, prompt_version=PROMPT, system="Return JSON only.", user=user, mode=mode
        )
        return str(json.loads(reply.text).get("rationale") or "") or None
    except (llm.MissingApiKey, llm.CacheMiss, json.JSONDecodeError) as exc:
        log.info("rationale_skipped", reason=str(exc)[:200])
        return None


def suggest(session: Session, *, chat: llm.ChatModel | None, mode: llm.CacheMode, model: str,
            events_for: Callable[[UUID], list[ProjectorEvent]] | None = None) -> list[ThresholdSuggestion]:  # fmt: skip
    since = clock.now() - timedelta(days=WINDOW_DAYS)
    load = events_for or (lambda d: _events(session, d))
    made: list[ThresholdSuggestion] = []
    for v, rule in session.execute(select(RuleVersion, Rule).join(Rule, Rule.id == RuleVersion.rule_id)
                                   .where(RuleVersion.status == "active")).tuples():  # fmt: skip
        reviews = session.execute(select(FindingReview.decision, FindingReview.reason_code, Finding.deal_id)
                                  .join(Finding, Finding.id == FindingReview.finding_id)
                                  .where(Finding.rule_id == rule.id, FindingReview.created_at >= since,
                                         FindingReview.decision.in_(("confirmed", "dismissed")))).all()  # fmt: skip
        reviewed = [Reviewed(r.deal_id, r.decision == "confirmed") for r in reviews
                    if not (r.decision == "dismissed" and r.reason_code == "data_error")]  # fmt: skip
        confirmed = sum(1 for r in reviewed if r.confirmed)
        dismissed = len(reviewed) - confirmed
        rate = fp_rate(confirmed, dismissed)
        if len(reviewed) < MIN_DECISIONS or rate <= MIN_FP_RATE:
            continue
        card = cs.RuleCard.model_validate(v.definition)
        base = params_of(card)
        events = {r.deal_id: load(r.deal_id) for r in reviewed}
        for name, p in card.parameters.items():
            if not p.tunable or session.execute(select(func.count()).select_from(ThresholdSuggestion).where(
                    ThresholdSuggestion.base_rule_version_id == v.id, ThresholdSuggestion.parameter == name,
                    ThresholdSuggestion.status == "pending")).scalar():  # fmt: skip
                continue
            current = Decimal(p.value)
            results: dict[Decimal, tuple[int, int]] = {}
            for value in sorted(set(grid(p)) | {current}):
                params = {**base, name: int(value) if p.type in ("int", "days") else value}
                c = sum(1 for r in reviewed if r.confirmed and _fires(card, params, events[r.deal_id]))
                d = sum(1 for r in reviewed if not r.confirmed and _fires(card, params, events[r.deal_id]))
                results[value] = (c, d)
            chosen = choose(results, confirmed, current)
            if chosen is None:
                continue
            stats = {"decisions": len(reviewed), "confirmed": confirmed, "dismissed": dismissed, "fp_rate": str(rate.quantize(Decimal("0.001"))),
                     "grid": {str(k): {"confirmed_kept": c, "dismissed_kept": d} for k, (c, d) in sorted(results.items())},
                     "chosen": str(chosen), "current": str(current)}  # fmt: skip
            row = ThresholdSuggestion(id=new_id(), rule_id=rule.id, base_rule_version_id=v.id, parameter=name,
                                      current_value=str(current), suggested_value=str(chosen), stats=stats,
                                      rationale=_rationale(chat, mode, model, rule, {"parameter": name, **stats}))  # fmt: skip
            session.add(row)
            made.append(row)
    session.flush()
    return made


def accept(session: Session, s: ThresholdSuggestion, decided_by: UUID) -> RuleVersion:
    """A new draft version with the suggested value (origin threshold_change); validation and approval follow."""
    if s.status != "pending":
        raise ValueError(f"suggestion is {s.status}")
    base = session.get(RuleVersion, s.base_rule_version_id)
    assert base is not None
    raw = json.loads(json.dumps(base.definition))
    raw["parameters"][s.parameter]["value"] = s.suggested_value
    cs.RuleCard.model_validate(raw)
    number = (
        session.execute(
            select(func.max(RuleVersion.version_no)).where(RuleVersion.rule_id == base.rule_id)
        ).scalar()
        or 0
    ) + 1
    v = RuleVersion(id=new_id(), rule_id=base.rule_id, version_no=number, status="draft", definition=raw,
                    definition_sha256=canonical_hash(raw), effective_from=clock.now().date() + timedelta(days=1),
                    origin="threshold_change", created_by=decided_by)  # fmt: skip
    session.add(v)
    session.flush()
    # The same law and the same test deals: only the parameter changed.
    for c in (
        session.execute(select(RuleCitation).where(RuleCitation.rule_version_id == base.id)).scalars().all()
    ):
        session.add(RuleCitation(id=new_id(), rule_version_id=v.id, document_version_id=c.document_version_id,
                                 section_id=c.section_id, quoted_text=c.quoted_text, char_start=c.char_start,
                                 char_end=c.char_end, verification=c.verification, verified_at=c.verified_at,
                                 verifier_version=c.verifier_version))  # fmt: skip
    for t in session.execute(select(RuleTest).where(RuleTest.rule_version_id == base.id)).scalars().all():
        session.add(RuleTest(id=new_id(), rule_version_id=v.id, name=t.name, deal_fixture=t.deal_fixture,
                             expected=t.expected, origin=t.origin))  # fmt: skip
    session.flush()
    s.status, s.decided_by, s.decided_at, s.resulting_rule_version_id = (
        "accepted",
        decided_by,
        clock.now(),
        v.id,
    )
    return v


__all__ = ["accept", "choose", "fp_rate", "grid", "suggest"]
