"""`dealtrace ml train-iforest` and `train-xgb` (spec 12.3). Both run as the owner role over every stored deal, write
ml_models (active model per name and product type) and an eval_runs row of kind model_training. The Isolation Forest run
also scores every product into product_price_scores."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from contextlib import AbstractContextManager
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.events.projector import ProjectorEvent
from app.ml import iforest, registry, xgb
from app.ml.features import CONFIRM_FEATURES, PRICING_FEATURES, confirm_row, pricing_rows
from app.ml.models import ProductPriceScore
from app.rules import deal_context
from app.rules.evaluator import PT, evaluate_card, params_of, select_version
from app.rules.load_gold import deals_for_replay

EvalSession = Callable[[], AbstractContextManager[Session]]
DATA_LABEL = "synthetic"


def _eval_run(session: Session, metrics: dict[str, Any], params: dict[str, Any]) -> None:
    session.execute(text("INSERT INTO eval_runs (id, kind, dataset_label, code_version, params, metrics) "
                         "VALUES (:i, 'model_training', :l, 'ml-1', CAST(:p AS jsonb), CAST(:m AS jsonb))"),
                    {"i": str(new_id()), "l": DATA_LABEL, "p": json.dumps(params), "m": json.dumps(metrics)})  # fmt: skip


def _latest_states(session: Session) -> list[tuple[UUID, UUID, dict[str, Any], dict[str, Any]]]:
    rows = session.execute(text(
        "SELECT v.deal_id, v.dealer_group_id, v.state, v.computed FROM deal_versions v "
        "JOIN deal_current c ON c.deal_id = v.deal_id AND c.last_seq = v.seq")).all()  # fmt: skip
    return [(r.deal_id, r.dealer_group_id, r.state, r.computed) for r in rows]


def train_iforest(session: Session, put: registry.Putter) -> dict[str, Any]:
    by_type: dict[str, list[tuple[UUID, UUID, dict[str, Any]]]] = defaultdict(list)
    for deal_id, group_id, state, computed in _latest_states(session):
        for row in pricing_rows(state, computed):
            by_type[str(row["product_type"])].append((deal_id, group_id, row))
    report: dict[str, Any] = {}
    now = clock.now()
    for ptype, items in sorted(by_type.items()):
        try:
            model, metrics = iforest.train(ptype, [r for _, _, r in items])
        except ValueError as exc:
            report[ptype] = {"skipped": str(exc)}
            continue
        model_row = registry.register(session, put, name="pricing_outlier_iforest", product_type=ptype, obj=model,
                                features=list(PRICING_FEATURES), params={"n_estimators": 200, "contamination": "auto",
                                "random_state": 42}, metrics=metrics, data_label=DATA_LABEL)  # fmt: skip
        for (deal_id, group_id, r), (s, pct, out) in zip(
            items, model.score([r for _, _, r in items]), strict=True
        ):
            session.add(ProductPriceScore(deal_id=deal_id, product_id=str(r["product_id"]), model_id=model_row.id,
                                          dealer_group_id=group_id, product_type=ptype,
                                          price=Decimal(str(r["price"])).quantize(Decimal("0.01")),
                                          outlier_score=Decimal(str(s)), percentile=Decimal(str(pct)), is_outlier=out,
                                          scored_at=now))  # fmt: skip
        session.flush()
        report[ptype] = {"model_id": str(model_row.id), "version": model_row.version, **metrics}
    _eval_run(session, report, {"model": "pricing_outlier_iforest"})
    return report


def price_percentiles(session: Session) -> dict[UUID, dict[str, float]]:
    """deal -> product type -> percentile from the active pricing models."""
    rows = session.execute(text(
        "SELECT s.deal_id, s.product_type, max(s.percentile) AS pct FROM product_price_scores s "
        "JOIN ml_models m ON m.id = s.model_id AND m.is_active GROUP BY s.deal_id, s.product_type")).all()  # fmt: skip
    out: dict[UUID, dict[str, float]] = defaultdict(dict)
    for r in rows:
        out[r.deal_id][r.product_type] = float(r.pct)
    return out


def train_xgb(session: Session, put: registry.Putter, eval_session: EvalSession) -> dict[str, Any]:
    """Labels in v1: a firing on a planted (or secondary) issue = confirmed (1), any other firing = dismissed (0)."""
    from app.review.pipeline import live_rules

    with eval_session() as es:
        positives = {(r.deal_id, r.expected_rule_key) for r in es.execute(text(
            "SELECT deal_id, expected_rule_key FROM injected_issues WHERE details->>'expected_result' = 'fire'")).all()}  # fmt: skip
    pct = price_percentiles(session)
    rule_codes: dict[str, int] = {}
    rows: list[dict[str, float]] = []
    labels: list[int] = []
    groups: list[str] = []
    rules_cache: dict[UUID, Any] = {}
    for d in deals_for_replay(session):
        rules = rules_cache.setdefault(d.dealer_group_id, live_rules(session, d.dealer_group_id))
        events: list[ProjectorEvent] = d.events
        ctx, facts = deal_context.build(events, dealer_state=d.dealer_state, tax_rate=d.tax_rate)
        provisional = events[-1].occurred_at.astimezone(PT).date()
        for lr in rules:
            v = select_version(
                lr.versions, facts.basis_date(lr.card(lr.versions[-1]).applies_to.date_basis) or provisional
            )
            if v is None:
                continue
            card = lr.card(v)
            ctx.params = params_of(card)
            r = evaluate_card(card, ctx, facts)
            if r.result != "fire":
                continue
            rows.append(confirm_row(rule_key=card.rule_key, rule_codes=rule_codes, severity=card.severity,
                                    exposure=r.exposure_usd, price_percentile=max(pct.get(d.deal_id, {}).values(), default=0.0),
                                    events=events, state=ctx.state, computed=ctx.computed))  # fmt: skip
            labels.append(1 if (d.deal_id, card.rule_key) in positives else 0)
            groups.append(str(d.deal_id))
    model, metrics = xgb.train(rows, labels, groups, rule_codes)
    row = registry.register(session, put, name="reviewer_confirm_xgb", product_type=None, obj=model,
                            features=list(CONFIRM_FEATURES), params={"max_depth": 4, "n_estimators": 300, "learning_rate": 0.05},
                            metrics=metrics, data_label=DATA_LABEL)  # fmt: skip
    report = {"model_id": str(row.id), "version": row.version, **metrics}
    _eval_run(session, report, {"model": "reviewer_confirm_xgb"})
    return report
