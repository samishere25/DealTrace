"""When a version activates, older drafts of the same rule are closed (rejected by the system with auto:superseded)
so they never wait in draft; newer drafts and other rules are untouched, and the one-off clean-up is safe to rerun."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.auth.models import User
from app.core.db import new_id
from app.rules.models import Rule, RuleVersion
from app.rules.versioning import SUPERSEDED_DRAFT, CitedDocument, Request, close_stale_drafts, transition

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]
IN_FORCE = [CitedDocument("Civ. Code 1784.41", "operative", date(2026, 10, 1), None)]


def _version(rule: Rule, no: int, status: str) -> RuleVersion:
    card = {"rule_key": rule.rule_key, "version": no}
    return RuleVersion(
        id=new_id(), rule_id=rule.id, version_no=no, status=status, definition=card,
        definition_sha256=hashlib.sha256(repr(card).encode()).hexdigest(), effective_from=date(2026, 10, 1),
        origin="gold",
    )  # fmt: skip


def test_activation_closes_older_drafts_of_the_same_rule(engines: Engines) -> None:
    # Never committed: the session closes with a rollback, so the shared test database is left as it was.
    with Session(engines("owner")) as s:
        rule = Rule(id=new_id(), rule_key=f"TS.STALE_DRAFT.X{new_id().hex[:8].upper()}", jurisdiction="CA",
                    title="Stale draft test", category="disclosure")  # fmt: skip
        other = Rule(id=new_id(), rule_key=f"TS.OTHER_RULE.X{new_id().hex[:8].upper()}", jurisdiction="CA",
                     title="Other rule", category="disclosure")  # fmt: skip
        reviewer = User(id=new_id(), email=f"r{new_id().hex[:8]}@harborline.example", password_hash="x",
                        display_name="Stale Draft Reviewer")  # fmt: skip
        s.add_all([rule, other, reviewer])
        s.flush()
        old, new, newer = (
            _version(rule, 1, "draft"),
            _version(rule, 2, "approved"),
            _version(rule, 3, "draft"),
        )
        new.approved_by = reviewer.id
        unrelated = _version(other, 1, "draft")
        s.add_all([old, new, newer, unrelated])
        s.flush()

        transition(s, new, Request(to="active", today=date(2026, 12, 3), cited=IN_FORCE))

        assert new.status == "active"
        assert old.status == "rejected" and old.rejected_by is None
        assert old.rejected_reason == f"{SUPERSEDED_DRAFT} (version 2 of this rule is active)"
        assert newer.status == "draft" and unrelated.status == "draft"
        # Nothing older is left, so the clean-up finds nothing for this rule.
        assert all(v.rule_id != rule.id for v in close_stale_drafts(s))


def test_a_reviewer_rejects_an_ai_draft_that_never_reached_review(engines: Engines) -> None:
    with Session(engines("owner")) as s:
        rule = Rule(id=new_id(), rule_key=f"TS.BLOCKED_DRAFT.X{new_id().hex[:8].upper()}", jurisdiction="CA",
                    title="Blocked AI draft test", category="disclosure")  # fmt: skip
        reviewer = User(id=new_id(), email=f"r{new_id().hex[:8]}@harborline.example", password_hash="x",
                        display_name="Blocked Draft Reviewer")  # fmt: skip
        s.add_all([rule, reviewer])
        s.flush()
        draft = _version(rule, 1, "draft")
        draft.origin = "ai_draft"
        s.add(draft)
        s.flush()

        transition(
            s, draft, Request(to="rejected", actor_id=reviewer.id, comment="Defines a term; creates no duty.")
        )

        assert draft.status == "rejected" and draft.rejected_by == reviewer.id
        assert draft.rejected_reason == "Defines a term; creates no duty."
