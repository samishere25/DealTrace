"""Phase 11 helpers behind the frontend switch-over: the impact-check split, the synthetic job's deal mix and the
benchmark of one synthetic batch."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.dms_sim import reference
from app.dms_sim.seed import apply_mix
from app.eval.detector_benchmark import job_result
from app.ui.extras import ImpactChange, allocate

BACKEND = Path(__file__).resolve().parents[2]


def test_allocate_adds_up_and_follows_the_weights() -> None:
    assert allocate(10, [5, 3, 2]) == [5, 3, 2]
    assert sum(allocate(7, [3, 3, 1])) == 7
    assert allocate(4, [1, 1, 1]) == [2, 1, 1]  # ties go to the first rooftop
    assert allocate(0, [3, 2]) == [0, 0]
    assert allocate(5, [0, 0]) == [0, 0]


def test_impact_change_needs_its_value() -> None:
    with pytest.raises(ValueError, match="effective date"):
        ImpactChange(type="effective_date")
    with pytest.raises(ValueError, match="threshold"):
        ImpactChange(type="threshold")
    assert ImpactChange(type="disable").type == "disable"


def test_apply_mix_leaves_the_calibrated_batch_alone_without_settings() -> None:
    cfg = reference.load_cfg(BACKEND)
    assert apply_mix(cfg, None) is cfg
    assert apply_mix(cfg, {}) is cfg


def test_apply_mix_scales_penetration_and_plant_rates() -> None:
    cfg = reference.load_cfg(BACKEND)
    a0 = cfg["A"]
    out = apply_mix(
        cfg, {"vsc_rate": 0.225, "gap_rate": 0.78, "products_per_deal": 1.715, "issue_rate": 0.21}
    )["A"]
    assert out["vsc_pen_gross"] == pytest.approx(a0["vsc_pen_gross"] / 2)
    assert out["gap_pen_of_eligible"] == pytest.approx(min(1.0, a0["gap_pen_of_eligible"] * 2))
    # the other products make up what VSC and GAP do not: 1.715 - 0.225 - 0.78 = 0.71, the calibrated share
    assert out["pen_paint_fabric"] == pytest.approx(a0["pen_paint_fabric"])
    assert sum(out["plant_rates"].values()) == pytest.approx(0.21)
    assert cfg["A"] is a0 and a0["vsc_pen_gross"] != out["vsc_pen_gross"]  # the loaded config is not changed


def test_job_result_limits_to_the_chosen_detectors() -> None:
    metrics = {"per_detector": [
        {"detector": "LATE_ADD_ON", "rule_key": "A", "support": 4, "tp": 3, "fp": 1, "fn": 1},
        {"detector": "PAYMENT_MASKING", "rule_key": "B", "support": 2, "tp": 2, "fp": 2, "fn": 0},
    ]}  # fmt: skip
    every = job_result(metrics, None)
    assert (every["true_positives"], every["false_positives"], every["false_negatives"]) == (5, 3, 1)
    assert every["issues_detected"] == 8 and every["issues_injected"] == 6
    one = job_result(metrics, ["LATE_ADD_ON"])
    assert [r["rule_key"] for r in one["per_detector"]] == ["A"]
    assert one["precision"] == 0.75 and one["recall"] == 0.75
    assert one["per_detector"][0]["detected"] == 4


def test_answer_key_cells_never_carry_nan() -> None:
    import math

    import pandas as pd

    from app.dms_sim.seed import _value

    row = next(pd.DataFrame([{"a": "high", "b": None}, {"a": None, "b": 3}]).itertuples())
    assert _value(row.a) == "high" and _value(row.b) is None and math.isnan(row.b)
    assert _value(float("nan")) is None and _value(pd.NaT) is None and _value(0) == 0 and _value("") == ""
