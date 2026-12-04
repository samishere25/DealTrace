"""Phase 8 (2/3): retirement and replay helpers, draftable sections, the activation message and the new routes."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app.core.errors import InvalidTransition
from app.main import create_app
from app.regwatch.handlers import draftable
from app.regwatch.models import DocumentSection
from app.regwatch.quote_verifier import verify
from app.regwatch.scenarios import _quote
from app.rules.versioning import CitedDocument, Request, VersionFacts, check


def _section(ref: str, words: int) -> DocumentSection:
    return DocumentSection(id=uuid.uuid4(), document_version_id=uuid.uuid4(), section_ref=ref,
                           text=" ".join(["word"] * words), char_start=0, char_end=words * 5, text_sha256="0" * 64)  # fmt: skip


def test_draftable_is_level_one_subdivisions_with_text() -> None:
    assert draftable(_section("§1784.42(a)", 30))
    assert not draftable(_section("§1784.42(a)(5)", 30))
    assert not draftable(_section("§1784.42", 30))
    assert not draftable(_section("§1784.42(b)", 5))


def test_seeded_quote_is_an_exact_prefix_that_verifies() -> None:
    text = (
        "(a) A dealer shall not  charge\nfor any add-on product that gives the buyer no benefit at all, ever."
    )
    q = _quote(text, words=10)
    assert text.startswith(q.split()[0]) and q in text and len(q.split()) == 10
    assert verify(q, text).verification == "verified"


def test_withdrawn_citation_gives_the_spec_message() -> None:
    facts = VersionFacts("approved", "human", None, [], date(2026, 12, 1))
    withdrawn = [CitedDocument("16 CFR 463", "withdrawn", date(2024, 1, 4), date(2026, 2, 12))]
    with pytest.raises(InvalidTransition, match="Cannot activate: cited document is withdrawn"):
        check(facts, Request(to="active", today=date(2026, 12, 2), cited=withdrawn))


def test_phase8_routes_are_mounted() -> None:
    paths = create_app().openapi()["paths"]
    for path, method in (("/api/v1/regwatch/inbox", "get"), ("/api/v1/regwatch/inbox/stream", "get"),
                         ("/api/v1/rule-retirements", "get"), ("/api/v1/rule-retirements/{proposal_id}/accept", "post"),
                         ("/api/v1/regwatch/replay", "post"), ("/api/v1/rules/{rule_id}/versions", "post"),
                         ("/api/v1/rule-versions/{version_id}", "patch"), ("/api/v1/rule-versions/{version_id}/validate", "post")):  # fmt: skip
        assert method in paths.get(path, {}), (path, method)


def test_blocked_reason_names_the_steps_whose_latest_run_failed() -> None:
    from datetime import UTC, datetime

    from app.regwatch.inbox import blocked_reason
    from app.rules.models import RuleValidationRun

    def run(kind: str, status: str, minute: int) -> RuleValidationRun:
        at = datetime(2026, 12, 4, 9, minute, tzinfo=UTC)
        return RuleValidationRun(id=uuid.uuid4(), rule_version_id=uuid.uuid4(), kind=kind, status=status,
                                 started_at=at, finished_at=at)  # fmt: skip

    assert blocked_reason([]) == "Validation has not run yet."
    runs = [run("schema", "passed", 1), run("unit_tests", "passed", 1), run("unit_tests", "failed", 5)]
    assert blocked_reason(runs) == "Did not pass validation (tests); it cannot reach review as drafted."
    assert blocked_reason([run("unit_tests", "failed", 1), run("unit_tests", "passed", 5)]) == (
        "Waiting for validation to finish."
    )
