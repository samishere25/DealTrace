"""Validation chain for rule drafts (spec 11.5). One run per version; every step writes a rule_validation_runs row.

1 schema          the card parses against rulecard-v1 and `inputs` matches the paths the check reads
2 quotes          every citation verified (an AI draft with a mismatch is rejected: auto:quote_mismatch)
3 unit_tests      every rule_tests fixture (a deal spec or an event list) through the real projector and evaluator;
                  at least one fire and one no_fire, all passing
4 impact_replay   the card on the latest version of every deal (rule_impact_results; never findings)
5 conflict_check  NetworkX graph against every live version (rule_conflicts)
6 benchmark       the impact results scored against the synthetic answer key, read through the dealtrace_eval role;
                  an eval_runs row (an independent signal; it does not gate the hand-off)
7 hand-off        steps 1-4 pass: draft -> in_review, and the Regulatory inbox is told (outbox regwatch.inbox)
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.events.models import Outbox
from app.events.projector import ProjectorEvent
from app.rules import card_schema as cs
from app.rules import deal_context, fixtures, gold, graph, versioning
from app.rules.evaluator import EVALUATOR_VERSION, evaluate_card, params_of
from app.rules.load_gold import deals_for_replay, impact_replay
from app.rules.models import Rule, RuleCitation, RuleConflict, RuleTest, RuleValidationRun, RuleVersion

TOPIC_INBOX = "regwatch.inbox"
LIVE = ("draft", "in_review", "changes_requested", "approved", "scheduled", "active")
EvalSession = Callable[[], AbstractContextManager[Session]]


@dataclass
class ChainReport:
    version_id: UUID
    steps: dict[str, bool] = field(default_factory=dict)
    summaries: dict[str, dict[str, Any]] = field(default_factory=dict)
    status: str = "draft"


def _run(session: Session, v: RuleVersion, kind: str, passed: bool, summary: dict[str, Any]) -> None:
    now = clock.now()
    session.add(RuleValidationRun(id=new_id(), rule_version_id=v.id, kind=kind, status="passed" if passed else "failed",
                                  summary=summary, started_at=now, finished_at=now))  # fmt: skip


def fixture_events(fixture: dict[str, Any]) -> list[ProjectorEvent]:
    """A stored test deal: a gold deal spec, or an AI-written event list."""
    if fixture.get("spec") is not None:
        return fixtures.build(fixture["spec"])
    out = []
    for i, e in enumerate(fixture.get("events", []), start=1):
        at = datetime.fromisoformat(str(e["occurred_at"]).replace("Z", "+00:00"))
        out.append(ProjectorEvent(int(e.get("seq", i)), e["event_type"], e["payload"], at, f"test-{i}"))
    return out


def run_tests(card: cs.RuleCard, tests: list[RuleTest]) -> list[dict[str, Any]]:
    results = []
    for t in tests:
        try:
            ctx, facts = deal_context.build(fixture_events(t.deal_fixture))
            ctx.params = params_of(card)
            got: str = evaluate_card(card, ctx, facts).result
        except Exception as exc:  # a broken fixture is a failed test, never a crash
            got = f"error: {type(exc).__name__}"
        want = gold.EXPECTED_RESULT.get(t.expected, t.expected)
        results.append({"name": t.name, "expected": t.expected, "result": got, "passed": got == want})
    return results


def _benchmark(
    eval_session: EvalSession, card: cs.RuleCard, fired: set[UUID], replayed: set[UUID]
) -> dict[str, Any]:
    with eval_session() as s:
        rows = s.execute(text("SELECT deal_id, details->>'expected_result' AS expected FROM injected_issues "
                              "WHERE expected_rule_key = :k"), {"k": card.rule_key}).all()  # fmt: skip
    expected_fire = {r.deal_id for r in rows if r.expected == "fire" and r.deal_id in replayed}
    if not rows:
        return {"labels": 0, "note": "no planted issues for this rule key"}
    tp, fp, fn = len(fired & expected_fire), len(fired - expected_fire), len(expected_fire - fired)
    precision = Decimal(tp) / (tp + fp) if tp + fp else Decimal(0)
    recall = Decimal(tp) / (tp + fn) if tp + fn else Decimal(0)
    return {"labels": len(rows), "tp": tp, "fp": fp, "fn": fn, "precision": str(precision.quantize(Decimal("0.001"))),
            "recall": str(recall.quantize(Decimal("0.001")))}  # fmt: skip


def run_chain(session: Session, version_id: UUID, *, replay_deals: bool = True, eval_session: EvalSession | None = None,
              today: Any = None) -> ChainReport:  # fmt: skip
    v = session.get(RuleVersion, version_id)
    if v is None:
        raise ValueError(f"rule version {version_id} not found")
    report = ChainReport(version_id, status=v.status)
    if v.status != "draft":
        report.summaries["chain"] = {"skipped": f"status is {v.status}"}
        return report
    # 1 schema
    try:
        card = cs.RuleCard.model_validate(v.definition)
        ok = sorted(card.inputs) == cs.compute_inputs(card.check) and not cs.needs_new_check(card.check)
        summary: dict[str, Any] = {"inputs_match": sorted(card.inputs) == cs.compute_inputs(card.check)}
    except Exception as exc:
        card, ok, summary = None, False, {"error": str(exc)[:1000]}
    report.steps["schema"], report.summaries["schema"] = ok, summary
    _run(session, v, "schema", ok, summary)
    if card is None:
        return report
    # 2 quotes
    cites = session.execute(select(RuleCitation).where(RuleCitation.rule_version_id == v.id)).scalars().all()
    quotes_ok = (
        bool(cites) and len(cites) == len(card.citations) and all(c.verification == "verified" for c in cites)
    )
    report.steps["quotes"] = quotes_ok
    report.summaries["quotes"] = {
        "verified": sum(c.verification == "verified" for c in cites),
        "total": len(card.citations),
    }
    _run(session, v, "quotes", quotes_ok, report.summaries["quotes"])
    if not quotes_ok and v.origin == "ai_draft":
        versioning.transition(session, v, versioning.Request(to="rejected", comment="auto:quote_mismatch"))
        report.status = "rejected"
        return report
    # 3 unit tests
    tests = session.execute(select(RuleTest).where(RuleTest.rule_version_id == v.id)).scalars().all()
    results = run_tests(card, list(tests))
    fire = sum(1 for t in tests if t.expected == "fire")
    no_fire = sum(1 for t in tests if t.expected == "no_fire")
    tests_ok = bool(results) and all(r["passed"] for r in results)
    report.steps["unit_tests"] = tests_ok and fire >= 1 and no_fire >= 1
    report.summaries["unit_tests"] = {"results": results, "evaluator": EVALUATOR_VERSION}
    _run(session, v, "unit_tests", report.steps["unit_tests"], report.summaries["unit_tests"])
    # 4 impact replay
    fired: set[UUID] = set()
    replayed: set[UUID] = set()
    if replay_deals:
        now = clock.now()
        run = RuleValidationRun(
            id=new_id(), rule_version_id=v.id, kind="impact_replay", status="running", started_at=now
        )
        session.add(run)
        session.flush()
        deals = deals_for_replay(session)
        replayed = {d.deal_id for d in deals}
        summary = impact_replay(session, [(v, card, run)], deals)[v.id]
        fired = set(session.execute(text("SELECT deal_id FROM rule_impact_results WHERE run_id = :r AND result = 'fire'"),
                                    {"r": str(run.id)}).scalars())  # fmt: skip
        run.status, run.summary, run.finished_at = "passed", summary, clock.now()
        report.steps["impact_replay"], report.summaries["impact_replay"] = True, summary
    else:
        report.steps["impact_replay"] = False
        report.summaries["impact_replay"] = {"skipped": True}
    # 5 conflict check
    others: dict[str, cs.RuleCard] = {}
    ids: dict[str, UUID] = {}
    for o, key in session.execute(select(RuleVersion, Rule.rule_key).join(Rule, Rule.id == RuleVersion.rule_id)
                                  .where(RuleVersion.status.in_(LIVE), RuleVersion.rule_id != v.rule_id)).tuples():  # fmt: skip
        try:
            others[f"{key}#v{o.version_no}"] = cs.RuleCard.model_validate(o.definition)
            ids[f"{key}#v{o.version_no}"] = o.id
        except Exception:  # noqa: S112  (a broken stored card cannot conflict)
            continue
    me = f"{card.rule_key}#v{v.version_no}"
    found = graph.conflicts(me, {**others, me: card})
    conflict_run = RuleValidationRun(id=new_id(), rule_version_id=v.id, kind="conflict_check", status="passed",
                                     started_at=clock.now(), finished_at=clock.now(),
                                     summary={"conflicts": [c.__dict__ for c in found]})  # fmt: skip
    session.add(conflict_run)
    session.flush()
    for c in found:
        session.add(RuleConflict(id=new_id(), run_id=conflict_run.id, rule_version_id=v.id, other_rule_version_id=ids[c.other],
                                 conflict_type=c.kind, explanation=c.explanation))  # fmt: skip
    report.steps["conflict_check"], report.summaries["conflict_check"] = True, conflict_run.summary or {}
    # 6 synthetic benchmark (independent signal)
    if eval_session is not None and replay_deals:
        bench = _benchmark(eval_session, card, fired, replayed)
        report.summaries["benchmark"] = bench
        session.execute(text("INSERT INTO eval_runs (id, kind, dataset_label, code_version, params, metrics) "
                             "VALUES (:i, 'rule_draft_vs_gold', 'synthetic', :c, CAST(:p AS jsonb), CAST(:m AS jsonb))"),
                        {"i": str(new_id()), "c": EVALUATOR_VERSION, "p": f'{{"rule_version_id": "{v.id}"}}',
                         "m": json.dumps(bench)})  # fmt: skip
    # 7 hand-off
    summary_v = versioning.ValidationSummary(
        schema_ok=report.steps["schema"], quotes_verified=quotes_ok, fire_tests=fire, no_fire_tests=no_fire,
        tests_passing=tests_ok, impact_replay_done=report.steps["impact_replay"], conflict_check_done=True)  # fmt: skip
    if not summary_v.problems():
        versioning.transition(
            session, v, versioning.Request(to="in_review", validation=summary_v, today=today)
        )
        session.add(Outbox(topic=TOPIC_INBOX, payload={"rule_version_id": str(v.id), "rule_key": card.rule_key,
                                                       "status": "in_review"}))  # fmt: skip
        report.status = "in_review"
    else:
        report.summaries["hand_off"] = {"problems": summary_v.problems()}
    session.flush()
    return report
