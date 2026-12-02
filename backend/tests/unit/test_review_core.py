"""Phase 7 (1/3): priority score (12.1), finding lifecycle (8.3 + accepted) and the reason-code confidence factor."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.errors import InvalidTransition, ValidationFailed
from app.review import findings as lifecycle
from app.review import scoring


def test_weights_come_from_config() -> None:
    w = scoring.weights()
    assert (w.severity, w.exposure, w.confidence) == (Decimal("0.45"), Decimal("0.35"), Decimal("0.20"))
    assert w.reason_factor == Decimal("0.75") and w.stage_contracted == Decimal("1.2")


def test_finding_score_formula_and_breakdown() -> None:
    score, b = scoring.finding_score(severity="medium", exposure_usd=Decimal("1000"), check_kind="benefit_simulation",
                                     reason_recorded=False, contracted=False)  # fmt: skip
    # 100 x (0.45 x 2/4 + 0.35 x 0.5 + 0.20 x 0.8) = 56.0
    assert score == Decimal("56.0000")
    assert (
        b["sev"] == "0.5000" and b["exposure"] == "0.5000" and b["conf"] == "0.8000" and b["stage"] == "1.0"
    )


def test_reason_code_lowers_confidence_but_never_switches_off() -> None:
    plain, _ = scoring.finding_score(severity="medium", exposure_usd=Decimal("0"), check_kind="event_and_field_checks",
                                     reason_recorded=False, contracted=False)  # fmt: skip
    with_reason, b = scoring.finding_score(severity="medium", exposure_usd=Decimal("0"), check_kind="event_and_field_checks",
                                           reason_recorded=True, contracted=False)  # fmt: skip
    assert with_reason == plain - Decimal("5") and b["conf"] == "0.7500" and with_reason > 0


def test_contracted_stage_and_cap() -> None:
    score, b = scoring.finding_score(severity="high", exposure_usd=Decimal("3300"), check_kind="event_and_field_checks",
                                     reason_recorded=False, contracted=True)  # fmt: skip
    assert b["uncapped"] == "106.5000" and score == Decimal("100.0000")


def test_hero_deal_priority_with_the_spec_weights() -> None:
    """The hero's late add-on alone reaches the cap, so the deal scores 100 (the spec's 87 is not reachable with the
    spec weights; the real number is reported, never hard-coded)."""
    late, _ = scoring.finding_score(severity="high", exposure_usd=Decimal("3300"), check_kind="event_and_field_checks",
                                    reason_recorded=False, contracted=True)  # fmt: skip
    assert scoring.deal_score([late, Decimal("60"), Decimal("40"), Decimal("30"), Decimal("20")]) == Decimal(
        "100.0000"
    )
    assert scoring.deal_score([Decimal("70"), Decimal("10")]) == Decimal("73.0000")
    assert scoring.deal_score([]) is None


def test_check_kind_and_reason_detection() -> None:
    assert scoring.check_kind_of(uses_benefit=True, uses_outlier=False) == "benefit_simulation"
    assert scoring.check_kind_of(uses_benefit=True, uses_outlier=True) == "outlier_score"
    assert scoring.reason_recorded({"reason_codes": [{"seq": 20, "reason_code": "customer_request"}]})
    assert not scoring.reason_recorded({"checks": []})


# --- lifecycle -----------------------------------------------------------------------------------------


def test_frontend_actions_map_to_spec_decisions() -> None:
    assert lifecycle.ACTION_TO_DECISION == {"fix_before_funding": "confirmed", "escalate": "escalated",
                                            "dismiss": "dismissed", "approve": "accepted"}  # fmt: skip
    assert (
        lifecycle.FRONTEND_STATUS["accepted"] == "Resolved"
        and lifecycle.FRONTEND_STATUS["confirmed"] == "In review"
    )


def test_decisions_on_an_open_finding_pass_through_review() -> None:
    assert lifecycle.plan("open", "confirmed", reason_code=None, note=None, evidence_viewed=True) == [
        "in_review",
        "confirmed",
    ]
    assert lifecycle.plan("open", "dismissed", reason_code="data_error", note="", evidence_viewed=False) == [
        "in_review",
        "dismissed",
    ]
    assert lifecycle.plan(
        "open", "accepted", reason_code=None, note="Customer asked for both products", evidence_viewed=False
    ) == ["accepted"]
    assert lifecycle.plan(
        "confirmed", "remediated", reason_code=None, note="GAP refunded", evidence_viewed=True
    ) == ["remediated"]


def test_guards() -> None:
    with pytest.raises(InvalidTransition, match="evidence"):
        lifecycle.plan("in_review", "confirmed", reason_code=None, note=None, evidence_viewed=False)
    with pytest.raises(ValidationFailed, match="reason code"):
        lifecycle.plan("in_review", "dismissed", reason_code=None, note="x", evidence_viewed=True)
    with pytest.raises(ValidationFailed, match="note"):
        lifecycle.plan("in_review", "escalated", reason_code=None, note="  ", evidence_viewed=True)
    with pytest.raises(ValidationFailed, match="note"):
        lifecycle.plan("open", "accepted", reason_code=None, note=None, evidence_viewed=True)
    with pytest.raises(InvalidTransition, match="cannot be marked"):
        lifecycle.plan("dismissed", "confirmed", reason_code=None, note=None, evidence_viewed=True)
    with pytest.raises(InvalidTransition):
        lifecycle.plan("in_review", "remediated", reason_code=None, note="x", evidence_viewed=True)


def test_auto_resolve_only_from_open_or_in_review() -> None:
    assert lifecycle.can_auto_resolve("open") and lifecycle.can_auto_resolve("in_review")
    assert not lifecycle.can_auto_resolve("confirmed") and not lifecycle.can_auto_resolve("dismissed")
