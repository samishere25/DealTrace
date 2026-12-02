"""Transparent priority score (spec 12.1). Weights come from data/scoring.yaml; every factor is kept in
score_breakdown so a reviewer can see why a finding ranks where it does."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "data" / "scoring.yaml"
CheckKind = Literal["event_and_field_checks", "benefit_simulation", "outlier_score"]


@dataclass(frozen=True)
class Weights:
    severity: Decimal
    exposure: Decimal
    confidence: Decimal
    exposure_full_at: Decimal
    severity_points: dict[str, int]
    confidence_by_kind: dict[str, Decimal]
    reason_factor: Decimal
    stage_contracted: Decimal
    stage_other: Decimal
    per_other: Decimal
    cap: Decimal


@cache
def weights(path: Path = CONFIG) -> Weights:
    c: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))

    def d(key: str) -> Decimal:
        return Decimal(str(c[key]))

    return Weights(
        severity=d("severity_weight"), exposure=d("exposure_weight"), confidence=d("confidence_weight"),
        exposure_full_at=d("exposure_full_at"), severity_points={k: int(v) for k, v in c["severity_points"].items()},
        confidence_by_kind={k: Decimal(str(v)) for k, v in c["confidence"].items()},
        reason_factor=d("reason_code_confidence_factor"), stage_contracted=d("stage_contracted"),
        stage_other=d("stage_other"), per_other=d("deal_per_other_finding"), cap=d("cap"),
    )  # fmt: skip


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def finding_score(
    *, severity: str, exposure_usd: Decimal | None, check_kind: CheckKind, reason_recorded: bool, contracted: bool,
    w: Weights | None = None,
) -> tuple[Decimal, dict[str, Any]]:  # fmt: skip
    w = w or weights()
    sev = Decimal(w.severity_points[severity]) / 4
    exposure = min(Decimal(1), (exposure_usd or Decimal(0)) / w.exposure_full_at)
    conf = w.confidence_by_kind[check_kind] * (w.reason_factor if reason_recorded else Decimal(1))
    stage = w.stage_contracted if contracted else w.stage_other
    raw = 100 * (w.severity * sev + w.exposure * exposure + w.confidence * conf) * stage
    score = _q(min(w.cap, raw))
    return score, {
        "severity": severity, "sev": str(_q(sev)), "exposure_usd": str(exposure_usd or Decimal(0)),
        "exposure": str(_q(exposure)), "check_kind": check_kind, "reason_recorded": reason_recorded, "conf": str(_q(conf)),
        "stage": str(stage), "weights": {"severity": str(w.severity), "exposure": str(w.exposure), "confidence": str(w.confidence)},
        "uncapped": str(_q(raw)), "score": str(score),
    }  # fmt: skip


def deal_score(scores: Iterable[Decimal], w: Weights | None = None) -> Decimal | None:
    """Highest open finding score plus a fixed amount for each other open finding, capped."""
    w = w or weights()
    ordered = sorted(scores, reverse=True)
    if not ordered:
        return None
    return _q(min(w.cap, ordered[0] + w.per_other * (len(ordered) - 1)))


def check_kind_of(uses_benefit: bool, uses_outlier: bool) -> CheckKind:
    if uses_outlier:
        return "outlier_score"
    if uses_benefit:
        return "benefit_simulation"
    return "event_and_field_checks"


def reason_recorded(evidence: dict[str, Any]) -> bool:
    """True when an event the check pointed at carries a reason code (it is shown in the evidence too)."""
    for check in evidence.get("checks", []):
        for e in check.get("events", []) or []:
            if isinstance(e, dict) and e.get("reason_code"):
                return True
    return bool(evidence.get("reason_codes"))
