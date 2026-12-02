"""Detector benchmark on the synthetic answer key (spec 7.4): per-rule and overall precision, recall, F1 and the
confusion matrix. Predictions come from evaluating every active rule on every stored deal in memory (nothing stored);
the labels are read through the dealtrace_eval role, the only role that can see injected_issues. A label expecting
`fire` (planted or secondary) is a positive; every other expected result is a negative. Writes an eval_runs row of kind
detector_benchmark with the dataset label (e.g. synthetic_v1)."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.db import new_id
from app.review.pipeline import live_rules
from app.review.views import frontend_type
from app.rules import deal_context
from app.rules.evaluator import EVALUATOR_VERSION, PT, evaluate_card, params_of, select_version
from app.rules.load_gold import deals_for_replay
from app.tenancy.models import DealerGroup

Key = tuple[UUID, str]  # (deal_id, rule_key)


@dataclass(frozen=True)
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0
    tn: int = 0

    @property
    def precision(self) -> float:
        return round(self.tp / (self.tp + self.fp), 4) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return round(self.tp / (self.tp + self.fn), 4) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return round(2 * p * r / (p + r), 4) if p + r else 0.0


def score(
    positives: set[Key],
    negatives: set[Key],
    predicted: set[Key],
    rule_keys: Iterable[str],
    deals: Iterable[UUID],
) -> dict[str, Any]:
    """Counts over every (deal, rule) pair; a pair with no label counts as a negative."""
    per: dict[str, Counts] = {}
    all_deals = list(deals)
    for rk in rule_keys:
        tp = fp = fn = tn = 0
        for d in all_deals:
            k = (d, rk)
            hit, want = k in predicted, k in positives
            tp, fp, fn, tn = (
                tp + (hit and want),
                fp + (hit and not want),
                fn + (want and not hit),
                tn + (not hit and not want),
            )
        per[rk] = Counts(tp, fp, fn, tn)
    total = Counts(*(sum(getattr(c, f) for c in per.values()) for f in ("tp", "fp", "fn", "tn")))
    return {
        "overall": {"precision": total.precision, "recall": total.recall, "f1": total.f1},
        "confusion_matrix": {"tp": total.tp, "fp": total.fp, "fn": total.fn, "tn": total.tn},
        "per_detector": [
            {
                "detector": frontend_type(rk),
                "rule_key": rk,
                "precision": c.precision,
                "recall": c.recall,
                "f1": c.f1,
                "support": c.tp + c.fn,
                "tp": c.tp,
                "fp": c.fp,
                "fn": c.fn,
            }
            for rk, c in sorted(per.items())
        ],
        "labelled_negatives": len(negatives),
    }


EvalSession = Callable[[], AbstractContextManager[Session]]


def run(session: Session, eval_session: EvalSession, *, created_by: UUID | None = None,
        deal_ids: set[UUID] | None = None, store: bool = True) -> dict[str, Any]:  # fmt: skip
    """Predict with every active rule on every deal (as the owner role), score against the answer key, store the run.
    With deal_ids only those deals are scored; with store=False no eval_runs row is written (a synthetic job)."""
    predicted: set[Key] = set()
    rule_keys: set[str] = set()
    deals = deals_for_replay(session, deal_ids)
    groups = {g.id for g in session.execute(select(DealerGroup)).scalars()}
    rules_by_group = {g: live_rules(session, g) for g in groups}
    for d in deals:
        ctx, facts = deal_context.build(d.events, dealer_state=d.dealer_state, tax_rate=d.tax_rate)
        provisional = d.events[-1].occurred_at.astimezone(PT).date()
        for lr in rules_by_group.get(d.dealer_group_id, []):
            rule_keys.add(lr.rule.rule_key)
            probe = lr.card(lr.versions[-1])
            v = select_version(lr.versions, facts.basis_date(probe.applies_to.date_basis) or provisional)
            if v is None:
                continue
            card = lr.card(v)
            ctx.params = params_of(card)
            if evaluate_card(card, ctx, facts).result == "fire":
                predicted.add((d.deal_id, card.rule_key))
    positives: set[Key] = set()
    negatives: set[Key] = set()
    labels: dict[str, int] = defaultdict(int)
    with eval_session() as es:
        rows = es.execute(text("SELECT deal_id, expected_rule_key, details->>'expected_result' AS expected, "
                               "details->>'batch_label' AS label FROM injected_issues WHERE expected_rule_key IS NOT NULL")).all()  # fmt: skip
    known = {d.deal_id for d in deals}
    for r in rows:
        if r.deal_id not in known:
            continue
        labels[r.label or "synthetic"] += 1
        (positives if r.expected == "fire" else negatives).add((r.deal_id, r.expected_rule_key))
    dataset = max(labels, key=lambda k: labels[k]) if labels else "synthetic"
    metrics = score(positives, negatives, predicted, sorted(rule_keys), known)
    metrics.update(dataset=dataset, deals=len(known), predictions=len(predicted), positives=len(positives))
    if not store:
        return metrics
    session.execute(text("INSERT INTO eval_runs (id, kind, dataset_label, code_version, params, metrics, created_by) "
                         "VALUES (:i, 'detector_benchmark', :l, :c, CAST(:p AS jsonb), CAST(:m AS jsonb), :u)"),
                    {"i": str(new_id()), "l": dataset, "c": EVALUATOR_VERSION, "p": json.dumps({"rules": sorted(rule_keys)}),
                     "m": json.dumps(metrics), "u": str(created_by) if created_by else None})  # fmt: skip
    return metrics


def job_result(metrics: dict[str, Any], detectors: list[str] | None) -> dict[str, Any]:
    """The benchmark of one synthetic batch in the Synthetic data page's shape, limited to the chosen detectors."""
    rows = [r for r in metrics["per_detector"] if not detectors or r["detector"] in detectors]
    total = Counts(sum(r["tp"] for r in rows), sum(r["fp"] for r in rows), sum(r["fn"] for r in rows), 0)
    return {
        "issues_injected": sum(r["support"] for r in rows),
        "issues_detected": total.tp + total.fp,
        "true_positives": total.tp,
        "false_positives": total.fp,
        "false_negatives": total.fn,
        "precision": total.precision,
        "recall": total.recall,
        "f1": total.f1,
        "per_detector": [
            {
                "detector": r["detector"],
                "rule_key": r["rule_key"],
                "injected": r["support"],
                "detected": r["tp"] + r["fp"],
                "true_positives": r["tp"],
                "false_positives": r["fp"],
                "false_negatives": r["fn"],
            }
            for r in rows
        ],
    }
