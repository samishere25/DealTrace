"""Pure builders from stored findings, rules and reviews to the frontend shapes (no database access)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from app.audit.models import AuditLog
from app.review import findings as lifecycle
from app.review.models import Finding, FindingReview
from app.review.schemas import AuditEventOut, DecisionOut, EvidenceItemOut, FindingOut, RuleOut
from app.rules.models import Rule, RuleVersion

# Rule keys with a frontend FindingType; other rules use their key's last part.
FRONTEND_TYPE = {
    "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED": "LATE_ADD_ON",
    "DT.POLICY.PAYMENT_MASKING": "PAYMENT_MASKING",
    "DT.POLICY.RATE_UP_AFTER_APPROVAL": "RATE_AFTER_APPROVAL",
    "DT.POLICY.VSC_WARRANTY_OVERLAP": "WARRANTY_OVERLAP",
    "DT.POLICY.GAP_NO_POSSIBLE_PAYOUT": "LOW_BENEFIT_GAP",
    "DT.POLICY.DUPLICATE_COVERAGE": "DUPLICATE_COVERAGE",
    "DT.POLICY.RATE_CHANGE_NO_REASON": "MISSING_REASON",
    "CA.CARS.LOWER_PAYMENT_WARNING": "LOWER_PAYMENT_WARNING",
}
DECISION_TO_ACTION = {
    "confirmed": "fix_before_funding",
    "escalated": "escalate",
    "dismissed": "dismiss",
    "accepted": "approve",
}
OP_LABEL = {
    "threshold": "Value", "compare_fields": "Comparison", "ratio": "Ratio", "temporal_order": "Order of events",
    "changed_after": "Change after", "event_present": "Event recorded", "event_absent": "Event missing",
    "field_missing": "Missing field", "product_present": "Product", "duplicate_product": "Duplicate product",
    "coverage_overlap": "Coverage overlap", "document_present": "Document", "benefit_simulation": "Benefit simulation",
    "outlier_score": "Price outlier",
}  # fmt: skip
JURISDICTION_NAME = {"US-CA": "California", "US-FED": "Federal", "POLICY": "Internal policy (not law)"}


def frontend_type(rule_key: str) -> str:
    return FRONTEND_TYPE.get(rule_key, rule_key.rsplit(".", 1)[-1])


def rule_keys_for_types(types: Sequence[str], known: Sequence[str]) -> list[str]:
    return [k for k in known if frontend_type(k) in set(types)]


def _first_event_id(check: dict[str, Any]) -> str | None:
    for e in check.get("events", []) or []:
        if isinstance(e, dict) and e.get("event_id"):
            return str(e["event_id"])
    a = check.get("anchor")
    return str(a["event_id"]) if isinstance(a, dict) and a.get("event_id") else None


def evidence_items(evidence: dict[str, Any]) -> list[EvidenceItemOut]:
    """Each check that held, in plain words, then any reason code recorded on the change behind it."""
    out = []
    for c in evidence.get("checks", []):
        if c.get("result") is True and c.get("sentence"):
            out.append(EvidenceItemOut(label=OP_LABEL.get(str(c.get("op")), "Check"), value=str(c["sentence"]),
                                       event_id=_first_event_id(c)))  # fmt: skip
    for r in evidence.get("reason_codes", []) or []:
        out.append(
            EvidenceItemOut(label=f"Reason recorded ({r.get('event_type')})", value=str(r.get("reason_code")))
        )
    if evidence.get("basis_date"):
        out.append(
            EvidenceItemOut(
                label="Rule version",
                value=f"v{evidence.get('rule_version_no')} in force on {evidence['basis_date']}",
            )
        )
    return out


def uncertainty(f: Finding) -> float:
    conf = Decimal(str((f.score_breakdown or {}).get("conf", "1")))
    return float(max(Decimal(0), min(Decimal(1), 1 - conf)).quantize(Decimal("0.001")))


def finding_out(f: Finding, deal_number: str, customer_exposure: Decimal) -> FindingOut:
    return FindingOut(
        id=f.public_id, deal_id=deal_number, type=frontend_type(f.rule_key), rule_key=f.rule_key, title=f.title,
        explanation=f.explanation, severity=f.severity,
        status=lifecycle.FRONTEND_STATUS[f.status],
        backend_status=f.status, detected_at=f.created_at, version_from=f.version_from or 0,
        version_to=f.version_to or 0, rule_id=f.rule_key, evidence=evidence_items(f.evidence),
        uncertainty=uncertainty(f), refund_exposure=f.exposure_usd or Decimal("0"), customer_exposure=customer_exposure,
        assignee_id=str(f.assigned_to) if f.assigned_to else None, lane=f.lane,
        label=f.label, priority_score=float(f.priority_score) if f.priority_score is not None else None,
        score_breakdown=f.score_breakdown,
    )  # fmt: skip


def shown_reviews(reviews: Sequence[FindingReview]) -> list[FindingReview]:
    """Hides the in_review step a decision on an open finding records on its way (same reviewer, same moment), so the
    history shows the decision once. A review someone started on its own is kept."""
    final = {(r.reviewer_id, r.created_at) for r in reviews if r.decision != "in_review"}
    return [r for r in reviews if r.decision != "in_review" or (r.reviewer_id, r.created_at) not in final]


def decision_out(r: FindingReview, public_id: str) -> DecisionOut:
    return DecisionOut(finding_id=public_id, action=DECISION_TO_ACTION.get(r.decision, r.decision),
                       decision=r.decision, reason_code=r.reason_code, note=r.note or "", actor_id=str(r.reviewer_id),
                       timestamp=r.created_at, escalated_to=str(r.escalated_to) if r.escalated_to else None)  # fmt: skip


def audit_out(row: AuditLog) -> AuditEventOut:
    return AuditEventOut(id=str(row.id), timestamp=row.at, actor_id=row.actor_id or row.actor_type, action=row.action,
                         entity=row.entity_type or "", entity_id=str(row.entity_id or ""), hash=row.hash,
                         prev_hash=row.prev_hash)  # fmt: skip


def rule_out(rule: Rule, v: RuleVersion, enabled: bool) -> RuleOut:
    d = v.definition
    sources = sorted({f"{c['document_external_id']} {c['section_ref']}" for c in d.get("citations", [])})
    lane = "policy" if rule.jurisdiction == "POLICY" else "law"
    return RuleOut(
        id=rule.rule_key, name=rule.title, description=str(d.get("summary", "")),
        jurisdiction=JURISDICTION_NAME.get(rule.jurisdiction, rule.jurisdiction), source="; ".join(sources),
        category=rule.category, effective_from=v.effective_from.isoformat(),
        effective_to=v.effective_to.isoformat() if v.effective_to else None,
        recorded_at=v.approved_at or v.created_at, version=f"v{v.version_no}", severity=d.get("severity", "medium"),
        status="Active" if v.status == "active" else "Draft", version_status=v.status, enabled=enabled, lane=lane,
        label=str(d.get("finding", {}).get("label", "")),
    )  # fmt: skip
