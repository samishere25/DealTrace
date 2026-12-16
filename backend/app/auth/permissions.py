"""Role permissions (spec 13.3). One table, checked by `require_action` and unit-tested row by row.

Where 13.3 is not explicit, 13.1, 13.2 and 8.3 decide: deciding a finding and pausing a rule are compliance
officer actions; changing a legal document's status is a legal reviewer action; an F&I manager may add notes
and documents to findings of their own dealers only; an auditor only reads.
"""

from __future__ import annotations

from enum import StrEnum

from app.auth.models import Role


class Action(StrEnum):
    READ = "read"  # deals, findings, rules, law
    USE_ASSISTANT = "use_assistant"
    ADD_FINDING_NOTES = "add_finding_notes"
    DECIDE_FINDING = "decide_finding"
    EDIT_DRAFT_RULES = "edit_draft_rules"
    REVIEW_RULE_VERSIONS = "review_rule_versions"  # approve, reject, request changes
    ACCEPT_SUGGESTIONS = "accept_suggestions"  # threshold suggestions and retirements
    CHANGE_LEGAL_STATUS = "change_legal_status"
    ADD_LEGAL_NOTE = "add_legal_note"  # a note on a finding escalated to legal; never a decision
    PAUSE_RULE = "pause_rule"
    READ_AUDIT = "read_audit"  # read the audit log and run verification
    ADMINISTER = "administer"  # users, sources, training and synthetic jobs


# Roles allowed group-wide, and roles allowed only for their own dealers.
ALL_DEALERS: dict[Action, frozenset[Role]] = {
    Action.READ: frozenset({"admin", "compliance_officer", "legal_reviewer", "auditor"}),
    Action.USE_ASSISTANT: frozenset({"admin", "compliance_officer", "legal_reviewer", "auditor"}),
    Action.ADD_FINDING_NOTES: frozenset({"compliance_officer"}),
    Action.DECIDE_FINDING: frozenset({"compliance_officer"}),
    Action.EDIT_DRAFT_RULES: frozenset({"compliance_officer", "legal_reviewer"}),
    Action.REVIEW_RULE_VERSIONS: frozenset({"compliance_officer", "legal_reviewer"}),
    Action.ACCEPT_SUGGESTIONS: frozenset({"compliance_officer", "legal_reviewer"}),
    Action.CHANGE_LEGAL_STATUS: frozenset({"legal_reviewer"}),
    Action.ADD_LEGAL_NOTE: frozenset({"legal_reviewer"}),
    Action.PAUSE_RULE: frozenset({"compliance_officer"}),
    Action.READ_AUDIT: frozenset({"admin", "compliance_officer", "auditor"}),
    Action.ADMINISTER: frozenset({"admin"}),
}
OWN_DEALER: dict[Action, frozenset[Role]] = {
    Action.READ: frozenset({"fi_manager"}),
    Action.USE_ASSISTANT: frozenset({"fi_manager"}),
    Action.ADD_FINDING_NOTES: frozenset({"fi_manager"}),
}


def allowed_everywhere(roles: set[str], action: Action) -> bool:
    return bool(roles & ALL_DEALERS.get(action, frozenset()))


def allowed_own_dealer(roles: set[str], action: Action) -> bool:
    return bool(roles & OWN_DEALER.get(action, frozenset()))
