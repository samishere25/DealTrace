"""Phase 9: features, Isolation Forest, XGBoost, the registry's hash check, benchmark scoring, draft-vs-gold and the
threshold-suggestion arithmetic."""

from __future__ import annotations

import random
import uuid
from decimal import Decimal

import pytest

from app.eval import detector_benchmark, draft_vs_gold
from app.events import catalog
from app.events.projector import ProjectorEvent, replay
from app.ml import features, iforest, registry, xgb
from app.review import feedback
from app.rules import card_schema as cs
from app.rules import gold
from tests.fixtures.hero import hero_events

CARDS = {f.card.rule_key: f.card for f in gold.load_all()}


def hero() -> tuple[list[ProjectorEvent], dict[str, object], dict[str, object]]:
    events = [
        ProjectorEvent(i, t, catalog.normalise(t, p), at, f"e{i}")
        for i, (t, p, at) in enumerate(hero_events(), 1)
    ]
    last = replay(events)[-1]
    return events, last.state, last.computed


def test_features_on_the_hero() -> None:
    events, state, computed = hero()
    rows = features.pricing_rows(state, computed)  # type: ignore[arg-type]
    assert {r["product_type"] for r in rows} == {"GAP", "VSC"}
    gap = next(r for r in rows if r["product_type"] == "GAP")
    assert (
        gap["price"] == 900.0
        and round(gap["price_to_financed"], 4) == round(900 / 31300, 4)
        and gap["condition_new"] == 1.0
    )
    n, minutes = features.change_timing(events)
    assert n == 3 and minutes > 0  # GAP, service contract, then the term change
    codes: dict[str, int] = {}
    row = features.confirm_row(
        rule_key="DT.POLICY.PAYMENT_MASKING",
        rule_codes=codes,
        severity="medium",
        exposure="5418.96",
        price_percentile=0.5,
        events=events,
        state=state,
        computed=computed,
    )  # type: ignore[arg-type]
    assert (
        set(row) == set(features.CONFIRM_FEATURES)
        and row["severity"] == 2.0
        and codes == {"DT.POLICY.PAYMENT_MASKING": 0}
    )


def _price_rows(n: int, outlier_at: set[int]) -> list[dict[str, float]]:
    rng = random.Random(7)  # noqa: S311  (test data, not cryptography)
    rows = []
    for i in range(n):
        price = 2000 * (2.2 if i in outlier_at else rng.uniform(0.85, 1.15))
        rows.append({"price": price, "price_to_financed": price / 30000, "term_months": 60.0, "vehicle_price": 30000.0,
                     "condition_new": 1.0})  # fmt: skip
    return rows


def test_isolation_forest_flags_overpriced_products() -> None:
    rows = _price_rows(200, {3, 50, 150})
    model, metrics = iforest.train("VSC", rows)
    scored = model.score(rows)
    flagged = {i for i, (_, _, out) in enumerate(scored) if out}
    assert {3, 50, 150} <= flagged and metrics["rows"] == 200
    assert scored[3][1] > scored[4][1]
    with pytest.raises(ValueError):
        iforest.train("THEFT", rows[:5])


def test_xgb_learns_synthetic_labels_with_a_deal_split() -> None:
    rng = random.Random(1)  # noqa: S311  (test data, not cryptography)
    rows, labels, groups = [], [], []
    for d in range(120):
        for _ in range(2):
            planted = rng.random() < 0.4
            rows.append(
                {f: rng.random() for f in features.CONFIRM_FEATURES}
                | {"exposure": 3000.0 if planted else 100.0}
            )
            labels.append(1 if planted else 0)
            groups.append(f"deal-{d}")
    model, m = xgb.train(rows, labels, groups, {"R": 0})
    assert m["auc"] is not None and m["auc"] > 0.9 and 0 <= m["brier"] < 0.2
    p = model.predict([rows[0], rows[1]])
    assert all(0.0 <= x <= 1.0 for x in p)
    with pytest.raises(ValueError):
        xgb.train(rows[:4], [1, 1, 1, 1], groups[:4], {})


def test_registry_checks_the_artifact_hash() -> None:
    data, sha = registry.dump({"model": 1})
    assert registry.load(lambda _k: data, "k", sha) == {"model": 1}
    with pytest.raises(ValueError, match="SHA-256"):
        registry.load(lambda _k: data + b"x", "k", sha)


def test_benchmark_scoring() -> None:
    d1, d2, d3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pos = {(d1, "R1"), (d2, "R1")}
    pred = {(d1, "R1"), (d3, "R1"), (d3, "R2")}
    m = detector_benchmark.score(pos, {(d3, "R1")}, pred, ["R1", "R2"], [d1, d2, d3])
    r1 = next(x for x in m["per_detector"] if x["rule_key"] == "R1")
    assert (
        (r1["tp"], r1["fp"], r1["fn"], r1["support"]) == (1, 1, 1, 2)
        and r1["precision"] == 0.5
        and r1["f1"] == 0.5
    )
    assert m["confusion_matrix"] == {"tp": 1, "fp": 2, "fn": 1, "tn": 2}


def test_draft_vs_gold() -> None:
    g = CARDS["CA.CARS.EV_OIL_CHANGE"]
    same = cs.RuleCard.model_validate({**g.model_dump(mode="json"), "rule_key": "CA.CARS.EV_OIL_AI"})
    r = draft_vs_gold.compare(same, g)
    assert r["field_match"] == 1.0 and r["citation_match"] == 1.0 and r["same_section_cited"]
    assert draft_vs_gold.pair(same, list(CARDS.values())) == g
    other = draft_vs_gold.compare(CARDS["CA.CARS.NITROGEN_LOW_PURITY"], g)
    assert other["citation_match"] < 1.0 and other["field_match"] == 1.0
    assert draft_vs_gold.summarise([r, other])["pairs"] == 2


def test_threshold_arithmetic() -> None:
    assert feedback.fp_rate(10, 10) == Decimal("0.5")
    p = CARDS["DT.POLICY.VSC_WARRANTY_OVERLAP"].parameters["min_overlap_months"]
    assert feedback.grid(p)[0] == Decimal(12) and feedback.grid(p)[-1] <= Decimal(36)
    results = {Decimal(24): (20, 10), Decimal(30): (19, 4), Decimal(36): (10, 0)}
    assert feedback.choose(results, 20, Decimal(24)) == Decimal(
        30
    )  # keeps 95% of confirmed, drops most dismissed
    assert feedback.choose({Decimal(24): (20, 0)}, 20, Decimal(24)) is None
