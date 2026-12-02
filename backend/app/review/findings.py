"""Finding lifecycle (spec 8.3, plus 'accepted' from the user decision of 2026-12-02).

(new) -> open                   system: an evaluation fired and no live finding exists for (deal, rule)
open -> in_review               compliance officer: a reviewer is assigned
open, in_review -> auto_resolved system: a later version before contract signing evaluates to pass (history kept)
in_review -> confirmed          compliance officer: the evidence endpoint was called first
in_review -> dismissed          compliance officer: reason_code required
in_review -> escalated          compliance officer: note required
confirmed, escalated -> remediated  compliance officer: remediation note (e.g. product refunded)
open, in_review, confirmed, escalated -> accepted  compliance officer: note required; the deal may fund as it stands

The frontend's actions map onto these: fix_before_funding -> confirmed, escalate -> escalated, dismiss -> dismissed,
approve -> accepted. A decision on an open finding first moves it to in_review (the decider becomes the reviewer).
An F&I manager may add notes but never change status; an auditor only reads.
"""

from __future__ import annotations

from typing import Literal

from app.core.errors import InvalidTransition, ValidationFailed

Decision = Literal["in_review", "confirmed", "dismissed", "escalated", "remediated", "accepted"]
TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_review", "auto_resolved", "accepted"},
    "in_review": {"confirmed", "dismissed", "escalated", "auto_resolved", "accepted"},
    "confirmed": {"remediated", "accepted"},
    "escalated": {"remediated", "accepted"},
}
REASON_CODES = ("documented_customer_request", "data_error", "rule_not_applicable", "benefit_exists", "other")
ACTION_TO_DECISION: dict[str, Decision] = {
    "fix_before_funding": "confirmed", "escalate": "escalated", "dismiss": "dismissed", "approve": "accepted",
}  # fmt: skip
# Backend status -> frontend FindingStatus.
FRONTEND_STATUS = {
    "open": "Open", "in_review": "In review", "confirmed": "In review", "escalated": "In review",
    "remediated": "Resolved", "auto_resolved": "Resolved", "accepted": "Resolved", "dismissed": "Dismissed",
}  # fmt: skip
LIVE = ("open", "in_review", "confirmed", "escalated")


def plan(
    status: str, decision: Decision, *, reason_code: str | None, note: str | None, evidence_viewed: bool
) -> list[str]:
    """The status path a reviewer's decision takes from the current status; raises when a guard fails."""
    text = (note or "").strip()
    path: list[str] = []
    current = status
    if current == "open" and decision not in ("in_review", "accepted"):
        path.append("in_review")
        current = "in_review"
    if decision not in TRANSITIONS.get(current, set()):
        raise InvalidTransition(
            f"A finding in status {status} cannot be marked {decision.replace('_', ' ')}."
        )
    if decision == "confirmed" and not evidence_viewed:
        raise InvalidTransition("Open the evidence before confirming the finding.")
    if decision == "dismissed" and reason_code not in REASON_CODES:
        raise ValidationFailed(f"Dismissing needs a reason code: {', '.join(REASON_CODES)}.")
    if decision in ("escalated", "remediated", "accepted") and not text:
        raise ValidationFailed(f"Add a note to mark the finding {decision}.")
    path.append(decision)
    return path


def can_auto_resolve(status: str) -> bool:
    return "auto_resolved" in TRANSITIONS.get(status, set())
