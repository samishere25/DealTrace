"""Phase 7 (2/3): mapping stored findings and rules to the frontend shapes."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from app.review.models import Finding, FindingReview
from app.review.views import (
    evidence_items,
    finding_out,
    frontend_type,
    rule_keys_for_types,
    rule_out,
    shown_reviews,
    uncertainty,
)
from app.rules import gold
from app.rules.models import Rule, RuleVersion

NOW = datetime(2026, 10, 20, 18, 12, tzinfo=UTC)


def _finding(**over: object) -> Finding:
    f = Finding(id=uuid.uuid4(), public_id="F-2292", dealer_group_id=uuid.uuid4(), deal_id=uuid.uuid4(),
                rule_id=uuid.uuid4(), rule_version_id=uuid.uuid4(), rule_key="DT.POLICY.PAYMENT_MASKING", lane="policy",
                label="Policy check " + chr(0x2013) + " review recommended", title="Term extended to hide a higher total cost",
                explanation="x", version_from=1, version_to=3, first_seen_seq=20, last_evaluated_seq=25, status="confirmed",
                severity="medium", exposure_usd=Decimal("5418.96"), priority_score=Decimal("71.5"),
                score_breakdown={"conf": "0.7500"}, created_at=NOW, updated_at=NOW,
                evidence={"checks": [
                    {"op": "changed_after", "result": True, "sentence": "state.term_months went from 60 to 72", "seq": 20,
                     "anchor": {"seq": 6, "type": "PRICE_ACCEPTED", "event_id": "ev-6"}},
                    {"op": "ratio", "result": True, "sentence": "payment ratio 0.966"},
                    {"op": "event_present", "result": False, "sentence": "not shown"}],
                    "reason_codes": [{"seq": 20, "event_type": "TERM_CHANGED", "reason_code": "customer_request"}],
                    "basis_date": "2026-10-20", "rule_version_no": 1})  # fmt: skip
    for k, v in over.items():
        setattr(f, k, v)
    return f


def test_frontend_types() -> None:
    assert frontend_type("DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED") == "LATE_ADD_ON"
    assert frontend_type("CA.CARS.LOWER_PAYMENT_WARNING") == "LOWER_PAYMENT_WARNING"
    assert frontend_type("CA.CARS.EV_OIL_CHANGE") == "EV_OIL_CHANGE"
    known = ["DT.POLICY.PAYMENT_MASKING", "CA.CARS.EV_OIL_CHANGE", "DT.POLICY.DUPLICATE_COVERAGE"]
    assert rule_keys_for_types(["PAYMENT_MASKING", "EV_OIL_CHANGE"], known) == known[:2]


def test_evidence_items_show_checks_that_held_and_reasons() -> None:
    items = evidence_items(_finding().evidence)
    assert [i.label for i in items] == [
        "Change after",
        "Ratio",
        "Reason recorded (TERM_CHANGED)",
        "Rule version",
    ]
    assert items[0].event_id == "ev-6" and items[2].value == "customer_request"


def test_finding_out_maps_status_lane_and_uncertainty() -> None:
    f = _finding()
    out = finding_out(f, "DT-10482", Decimal("5418.96"))
    assert (out.id, out.deal_id, out.type, out.status, out.backend_status) == (
        "F-2292",
        "DT-10482",
        "PAYMENT_MASKING",
        "In review",
        "confirmed",
    )
    assert out.lane == "policy" and out.label.startswith("Policy check")
    assert uncertainty(f) == 0.25 and out.uncertainty == 0.25
    assert out.model_dump(mode="json")["refund_exposure"] == 5418.96
    assert finding_out(_finding(status="accepted"), "DT-1", Decimal("0")).status == "Resolved"


def test_rule_out_uses_the_card() -> None:
    card = next(f for f in gold.load_all() if f.card.rule_key == "DT.POLICY.PAYMENT_MASKING")
    rule = Rule(
        id=uuid.uuid4(),
        rule_key=card.card.rule_key,
        jurisdiction="POLICY",
        title=card.card.title,
        category="financing",
    )
    v = RuleVersion(id=uuid.uuid4(), rule_id=rule.id, version_no=1, status="active", definition=card.raw,
                    definition_sha256="0" * 64, effective_from=date(2026, 1, 1), origin="gold", created_at=NOW)  # fmt: skip
    out = rule_out(rule, v, enabled=True)
    assert (out.id, out.status, out.version, out.lane, out.jurisdiction) == (
        "DT.POLICY.PAYMENT_MASKING",
        "Active",
        "v1",
        "policy",
        "Internal policy (not law)",
    )
    assert out.source == "DT-POLICY-v1 §7" and out.label.startswith("Policy check")
    assert out.version_status == "active"
    v.status = "rejected"
    shown = rule_out(rule, v, enabled=True)
    assert (shown.status, shown.version_status) == ("Draft", "rejected")


def test_escalated_has_its_own_label() -> None:
    assert finding_out(_finding(status="escalated"), "DT-1", Decimal("0")).status == "Escalated"


def test_history_hides_the_in_review_step_a_decision_passes_through() -> None:
    me, other = uuid.uuid4(), uuid.uuid4()
    later = datetime(2026, 12, 6, 13, 0, tzinfo=UTC)

    def review(decision: str, who: uuid.UUID, at: datetime) -> FindingReview:
        return FindingReview(id=uuid.uuid4(), finding_id=uuid.uuid4(), dealer_group_id=uuid.uuid4(), reviewer_id=who,
                             decision=decision, created_at=at)  # fmt: skip

    implicit, escalated = review("in_review", me, NOW), review("escalated", me, NOW)
    started = review("in_review", other, later)  # a review someone opened on its own stays
    assert shown_reviews([implicit, escalated, started]) == [escalated, started]
