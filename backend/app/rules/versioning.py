"""Rule version state machine with activation gates (spec 8.2).

draft -> in_review (system, after the validation chain) | rejected (system: an AI draft failed schema or quote checks,
         or any older draft once a newer version of the same rule activates: auto:superseded)
                                                | rejected (a reviewer, AI drafts only, reason required: an AI draft
                                                  that cannot pass validation would otherwise wait in draft forever)
in_review -> changes_requested (comment required) | approved (four-eyes) | rejected (reason required)
changes_requested -> draft (an editor; appended to edited_by, validation runs again)
approved -> scheduled (effective_from after today) | active (effective_from today or earlier)
scheduled -> active (daily job on effective_from)
active -> superseded (a newer version of the same rule activates; effective_to = its effective_from)
active, scheduled -> retired (accepted retirement proposal or a manual retire with a reason)

Activation checks the law's own status: every cited document must be in force on effective_from, and a cited
document that is withdrawn, vacated, repealed or failed blocks activation. Every transition writes audit_log;
activation writes outbox rule.version_activated.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core import clock
from app.core.errors import InvalidTransition
from app.events.models import Outbox
from app.regwatch.models import DocumentVersion, LegalDocument
from app.rules.models import Rule, RuleCitation, RuleVersion

Status = Literal[
    "draft", "in_review", "changes_requested", "approved", "scheduled", "active", "superseded", "rejected", "retired",
]  # fmt: skip
TRANSITIONS: dict[str, set[str]] = {
    "draft": {"in_review", "rejected"},
    "in_review": {"changes_requested", "approved", "rejected"},
    "changes_requested": {"draft"},
    "approved": {"scheduled", "active"},
    "scheduled": {"active", "retired"},
    "active": {"superseded", "retired"},
}
SYSTEM_ONLY = {("draft", "in_review"), ("approved", "scheduled"), ("approved", "active"),
               ("scheduled", "active"), ("active", "superseded")}  # fmt: skip
# Done by the system or by a person, each with its own guard in check().
EITHER = {("draft", "rejected")}
# The internal policy's "adopted" counts as in force for policy-lane rules (law lane: operative or effective).
IN_FORCE = {"operative", "effective", "adopted"}
# An older draft left behind when a newer version of its rule activates is closed with this reason. It is rejected,
# not superseded: superseded versions still judge the deals of their day, and this draft was never in force.
SUPERSEDED_DRAFT = "auto:superseded"
ENDED = {"withdrawn", "vacated", "repealed", "failed"}


@dataclass(frozen=True)
class ValidationSummary:
    """What the validation chain (spec 11.5) found; draft -> in_review needs all of it."""

    schema_ok: bool
    quotes_verified: bool
    fire_tests: int
    no_fire_tests: int
    tests_passing: bool
    impact_replay_done: bool
    conflict_check_done: bool

    def problems(self) -> list[str]:
        out = []
        if not self.schema_ok:
            out.append("the card does not parse against rulecard-v1")
        if not self.quotes_verified:
            out.append("not every citation is verified")
        if self.fire_tests < 1 or self.no_fire_tests < 1:
            out.append("it needs at least one fire and one no_fire test")
        if not self.tests_passing:
            out.append("not every test passes")
        if not self.impact_replay_done:
            out.append("the impact replay has not finished")
        if not self.conflict_check_done:
            out.append("the conflict check has not finished")
        return out


@dataclass(frozen=True)
class CitedDocument:
    label: str
    legal_status: str
    operative_on: date | None
    ended_on: date | None


@dataclass
class Request:
    """One requested transition. actor_id None means the system."""

    to: Status
    actor_id: UUID | None = None
    comment: str | None = None
    validation: ValidationSummary | None = None
    today: date | None = None
    cited: Sequence[CitedDocument] = field(default_factory=list)
    legal_end_date: date | None = None


@dataclass(frozen=True)
class VersionFacts:
    status: str
    origin: str
    created_by: UUID | None
    edited_by: Sequence[UUID]
    effective_from: date


def activation_blockers(effective_from: date, cited: Sequence[CitedDocument]) -> list[str]:
    if not cited:
        return ["the rule cites no document"]
    out = []
    for d in cited:
        if d.legal_status in ENDED:
            out.append(f"cited document is {d.legal_status} ({d.label})")
        elif d.legal_status not in IN_FORCE:
            out.append(f"{d.label} is {d.legal_status}, not in force")
        elif d.operative_on is not None and d.operative_on > effective_from:
            out.append(f"{d.label} is in force only from {d.operative_on.isoformat()}")
        elif d.ended_on is not None and d.ended_on <= effective_from:
            out.append(f"{d.label} ended on {d.ended_on.isoformat()}")
    return out


def check(v: VersionFacts, r: Request) -> None:
    """Raise InvalidTransition unless the transition and every guard of spec 8.2 allow it."""
    frm, to = v.status, r.to
    if to not in TRANSITIONS.get(frm, set()):
        raise InvalidTransition(f"A rule version cannot move from {frm} to {to}.")
    system = r.actor_id is None
    if (frm, to) in SYSTEM_ONLY and not system:
        raise InvalidTransition(f"{frm} -> {to} is done by the system, not by a person.")
    if (frm, to) not in SYSTEM_ONLY | EITHER and system:
        raise InvalidTransition(f"{frm} -> {to} needs a person.")
    today = r.today or clock.now().date()
    if (frm, to) == ("draft", "in_review"):
        if r.validation is None:
            raise InvalidTransition("The validation chain has not run.")
        problems = r.validation.problems()
        if problems:
            raise InvalidTransition("Validation is not complete: " + "; ".join(problems) + ".")
    elif (frm, to) == ("draft", "rejected") and not system:
        if v.origin != "ai_draft":
            raise InvalidTransition(
                "Only an AI draft can be rejected before review; other drafts go through validation first."
            )
        if not (r.comment or "").strip():
            raise InvalidTransition("A comment is required.")
    elif (frm, to) == ("draft", "rejected"):
        reason = r.comment or ""
        if v.origin != "ai_draft" and not reason.startswith(SUPERSEDED_DRAFT):
            raise InvalidTransition(
                "Only AI drafts, or drafts older than an active version of the same rule, are rejected automatically;"
                " other drafts stay in draft."
            )
        if not reason.startswith("auto:"):
            raise InvalidTransition("An automatic rejection needs a reason such as auto:quote_mismatch.")
    elif to in ("changes_requested", "rejected", "retired") and not (r.comment or "").strip():
        raise InvalidTransition("A comment is required.")
    elif to == "approved" and (r.actor_id == v.created_by or r.actor_id in set(v.edited_by)):
        raise InvalidTransition(
            "Four-eyes: the approver must not be the author or an editor of this version."
        )
    elif to == "scheduled" and v.effective_from <= today:
        raise InvalidTransition("Only a version whose effective date is after today is scheduled.")
    elif to == "active":
        if v.effective_from > today:
            raise InvalidTransition(f"This version takes effect on {v.effective_from.isoformat()}.")
        blockers = activation_blockers(v.effective_from, r.cited)
        if blockers:
            raise InvalidTransition("Cannot activate: " + "; ".join(blockers) + ".")


# --- database side -------------------------------------------------------------------------------


def cited_documents(session: Session, version_id: UUID) -> list[CitedDocument]:
    rows = session.execute(
        select(LegalDocument)
        .join(DocumentVersion, DocumentVersion.document_id == LegalDocument.id)
        .join(RuleCitation, RuleCitation.document_version_id == DocumentVersion.id)
        .where(RuleCitation.rule_version_id == version_id)
        .distinct()
    ).scalars()
    return [
        CitedDocument(d.citation or d.external_id, d.legal_status, d.operative_on, d.ended_on) for d in rows
    ]


def _facts(v: RuleVersion) -> VersionFacts:
    return VersionFacts(v.status, v.origin, v.created_by, list(v.edited_by or []), v.effective_from)


def _audit(
    session: Session, v: RuleVersion, frm: str, to: str, actor: UUID | None, comment: str | None
) -> None:
    audit.append_sync(
        session,
        audit.AuditEntry(
            action="RULE_VERSION_STATUS_CHANGED", actor_type="user" if actor else "system",
            actor_id=str(actor) if actor else "rules", entity_type="rule_version", entity_id=v.id,
            before={"status": frm}, after={"status": to, "comment": comment},
        ),
    )  # fmt: skip


def transition(session: Session, v: RuleVersion, r: Request) -> RuleVersion:
    """Apply one transition with its guards and side effects. The caller commits."""
    if r.to == "active" and not r.cited:
        r.cited = cited_documents(session, v.id)
    check(_facts(v), r)
    frm, now = v.status, clock.now()
    if r.to == "approved":
        v.approved_by, v.approved_at, v.approval_note = r.actor_id, now, r.comment
    elif r.to == "rejected":
        v.rejected_by, v.rejected_reason = r.actor_id, r.comment
    elif r.to == "draft" and r.actor_id is not None and r.actor_id not in (v.edited_by or []):
        v.edited_by = [*(v.edited_by or []), r.actor_id]
    elif r.to == "retired":
        end = r.legal_end_date or (r.today or now.date())
        if end > v.effective_from:  # retired before it took effect: it was never in force, the range stays
            v.effective_to = end
    elif r.to == "scheduled":
        _end_current_at(session, v)
    elif r.to == "active":
        _end_current_at(session, v)
        _supersede_older(session, v)
        _close_older_drafts(session, v)
    v.status, v.status_changed_at = r.to, now
    session.flush()
    _audit(session, v, frm, r.to, r.actor_id, r.comment)
    if r.to == "active":
        rule = session.get(Rule, v.rule_id)
        session.add(Outbox(topic="rule.version_activated", payload={
            "rule_version_id": str(v.id), "rule_key": rule.rule_key if rule else None,
            "effective_from": v.effective_from.isoformat()}))  # fmt: skip
    return v


def _current(session: Session, new: RuleVersion) -> list[RuleVersion]:
    return list(session.execute(
        select(RuleVersion).where(RuleVersion.rule_id == new.rule_id, RuleVersion.status == "active",
                                  RuleVersion.id != new.id)
    ).scalars())  # fmt: skip


def _end_current_at(session: Session, new: RuleVersion) -> None:
    """The active version ends where the new one starts (the database forbids overlapping in-force ranges, and
    a scheduled version already counts). A start on or before the current one's own start cannot follow it."""
    for o in _current(session, new):
        if new.effective_from <= o.effective_from:
            raise InvalidTransition(
                "A new version must take effect after the active version's effective date."
            )
        if o.effective_to is None or o.effective_to > new.effective_from:
            o.effective_to = new.effective_from
    session.flush()


def _supersede_older(session: Session, new: RuleVersion) -> None:
    for o in _current(session, new):
        o.status, o.status_changed_at = "superseded", clock.now()
        session.flush()
        _audit(session, o, "active", "superseded", None, f"superseded by version {new.version_no}")


def _close_older_drafts(session: Session, new: RuleVersion) -> list[RuleVersion]:
    """Drafts of the same rule with a lower version number can never take effect after `new`: close them."""
    older = session.execute(
        select(RuleVersion).where(RuleVersion.rule_id == new.rule_id, RuleVersion.status == "draft",
                                  RuleVersion.version_no < new.version_no, RuleVersion.id != new.id)
    ).scalars().all()  # fmt: skip
    reason = f"{SUPERSEDED_DRAFT} (version {new.version_no} of this rule is active)"
    return [transition(session, o, Request(to="rejected", comment=reason)) for o in older]


def close_stale_drafts(session: Session) -> list[RuleVersion]:
    """One-off clean-up for drafts left behind before activation closed them: for every active version, close the
    older drafts of its rule. Safe to run again."""
    active = session.execute(select(RuleVersion).where(RuleVersion.status == "active")).scalars().all()
    return [d for v in active for d in _close_older_drafts(session, v)]


def activate_due(session: Session, today: date | None = None) -> list[RuleVersion]:
    """Daily job: scheduled versions whose effective_from has come. A blocked one stays scheduled."""
    day = today or clock.now().date()
    done = []
    due = (
        session.execute(
            select(RuleVersion).where(RuleVersion.status == "scheduled", RuleVersion.effective_from <= day)
        )
        .scalars()
        .all()
    )
    for v in due:
        try:
            done.append(transition(session, v, Request(to="active", today=day)))
        except InvalidTransition:
            continue
    return done
