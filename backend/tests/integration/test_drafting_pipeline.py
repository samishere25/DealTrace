"""Phase 8 "Done when" against real Postgres with a stubbed LLM: a good draft reaches in_review; a draft with a wrong
quote is rejected with auto:quote_mismatch; a needs_new_check draft is rejected and shown in the inbox; approving a
draft that cites the withdrawn FTC CARS Rule is refused with "Cannot activate: cited document is withdrawn"."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.regwatch import llm, scenarios
from app.regwatch.drafter import draft_section
from app.regwatch.models import DocumentSection, LegalDocument
from app.regwatch.replay import load_seed
from app.regwatch.validation import run_chain
from app.rules import fixtures, gold, versioning
from app.rules.models import RuleVersion

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]


class StubChat:
    model = "stub"

    def __init__(self, answers: list[str]) -> None:
        self.answers = answers

    def complete(self, system: str, user: str) -> llm.Reply:
        return llm.Reply(self.answers.pop(0), self.model, 10, 10, 1)


def _store(key: str, data: bytes, mime: str) -> None:
    return None


def _card(key: str, **over: Any) -> str:
    raw = dict(next(f for f in gold.load_all() if f.card.rule_key == "CA.CARS.EV_OIL_CHANGE").raw)
    raw.update(rule_key=key, **over)
    return json.dumps(raw)


def _tests() -> str:
    f = next(f for f in gold.load_all() if f.card.rule_key == "CA.CARS.EV_OIL_CHANGE")
    out = []
    for t in f.tests:
        if t.spec is not None and t.expected in ("fire", "no_fire"):
            out.append({"name": t.name, "expected": t.expected, "given": t.given,
                        "events": [{"event_type": e.event_type, "occurred_at": e.occurred_at.isoformat(), "payload": e.payload}
                                   for e in fixtures.build(t.spec)]})  # fmt: skip
    return json.dumps({"tests": out})


def _target(s: Session) -> DocumentSection:
    doc = s.execute(select(LegalDocument).where(LegalDocument.external_id == "CIV-1784.42")).scalar_one()
    from app.regwatch import legal_status

    v = legal_status.latest_version(s, doc.id)
    assert v is not None
    return s.execute(select(DocumentSection).where(DocumentSection.document_version_id == v.id,
                                                   DocumentSection.section_ref == "§1784.42(a)")).scalar_one()  # fmt: skip


def test_drafts_with_a_stub_model(engines: Engines, tmp_path: Any) -> None:
    with Session(engines("owner")) as s, s.begin():
        if s.execute(select(LegalDocument).where(LegalDocument.external_id == "CIV-1784.42")).first() is None:
            load_seed(s, store=_store, embedder=None)
    with Session(engines("owner")) as s, s.begin():
        target = _target(s)
        good = draft_section(
            s,
            target.id,
            chat=StubChat(["not json", _card("CA.CARS.EV_OIL_AI"), _tests()]),
            mode="off",
            model="stub",
        )
        assert good.status == "draft" and good.tests_saved >= 4 and len(good.run_ids) == 3
        assert good.version_id is not None
        report = run_chain(s, good.version_id, replay_deals=True)
        assert report.status == "in_review", report.summaries

        bad_quote = json.loads(_card("CA.CARS.EV_OIL_BADQUOTE"))
        bad_quote["citations"][0]["quote"] = (
            "A dealer may charge for anything at all that the buyer agrees to pay for"
        )
        wrong = draft_section(s, target.id, chat=StubChat([json.dumps(bad_quote)]), mode="off", model="stub")
        assert wrong.status == "rejected" and wrong.reason == "auto:quote_mismatch"

        blocked = draft_section(s, target.id, chat=StubChat([_card("CA.CARS.REFUND_48H", check={
            "op": "needs_new_check", "description": "refund within 48 hours"})]), mode="off", model="stub")  # fmt: skip
        assert blocked.status == "rejected" and blocked.reason == "auto:needs_new_check"
        v = s.get(RuleVersion, blocked.version_id)
        assert v is not None and (v.rejected_reason or "").startswith("auto:needs_new_check")

    with Session(engines("owner")) as s, s.begin():
        rep = scenarios.ftc_cars_withdrawal(s)
        assert rep.version_id is not None and rep.status == "in_review", rep.notes
        v = s.get(RuleVersion, rep.version_id)
        assert v is not None
        versioning.transition(s, v, versioning.Request(to="approved", actor_id=_reviewer(s)))
        with pytest.raises(Exception, match="Cannot activate: cited document is withdrawn"):
            versioning.transition(s, v, versioning.Request(to="active", today=date(2026, 12, 2)))


def _reviewer(s: Session) -> Any:
    from sqlalchemy import text

    from app.core.db import new_id

    uid = new_id()
    s.execute(text("INSERT INTO users (id, email, password_hash, display_name) VALUES (:u, :e, 'x', 'Reviewer')"),
              {"u": uid, "e": f"reviewer-{uid}@harborline.example"})  # fmt: skip
    return uid
