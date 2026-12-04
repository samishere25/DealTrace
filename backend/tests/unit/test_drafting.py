"""Phase 8 (1/3): LLM cache modes with a stub model, card and test parsing, the conflict graph and the test runner."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from app.regwatch import drafter, llm
from app.regwatch.validation import fixture_events, run_tests
from app.rules import card_schema as cs
from app.rules import fixtures, gold, graph
from app.rules.models import RuleTest

CARDS = {f.card.rule_key: f for f in gold.load_all()}


class StubChat:
    model = "stub-model"

    def __init__(self, answers: list[str]) -> None:
        self.answers, self.calls = list(answers), 0

    def complete(self, system: str, user: str) -> llm.Reply:
        self.calls += 1
        return llm.Reply(self.answers.pop(0), self.model, 100, 50, 5)


def test_cache_modes(tmp_path: Path) -> None:
    chat = StubChat(['{"a": 1}', '{"a": 2}'])
    kw = {"model": "m", "prompt_version": "p", "system": "s", "user": "u", "cache_dir": tmp_path}
    with pytest.raises(llm.CacheMiss):
        llm.complete(chat, mode="read", **kw)  # type: ignore[arg-type]
    first, sha = llm.complete(chat, mode="readwrite", **kw)  # type: ignore[arg-type]
    assert first.text == '{"a": 1}' and not first.cache_hit and (tmp_path / f"{sha}.json").exists()
    again, _ = llm.complete(chat, mode="read", **kw)  # type: ignore[arg-type]
    assert again.cache_hit and again.text == '{"a": 1}' and chat.calls == 1
    off, _ = llm.complete(chat, mode="off", **kw)  # type: ignore[arg-type]
    assert off.text == '{"a": 2}' and chat.calls == 2


def test_missing_key_message_never_asks_for_the_key_in_chat(tmp_path: Path) -> None:
    with pytest.raises(llm.MissingApiKey, match=r"backend/.env"):
        llm.complete(
            None, model="m", prompt_version="p", system="s", user="u", mode="off", cache_dir=tmp_path
        )


def test_prompts_exist_and_say_the_rules() -> None:
    text, sha = llm.prompt("rule_draft_v1")
    assert len(sha) == 64 and "needs_new_check" in text and "Potential violation" in text and "fraud" in text
    assert "{{json_schema}}" in text and "{{sections}}" in text
    tests, _ = llm.prompt("test_gen_v1")
    assert '2 expected to "fire" and 2 expected to "no_fire"' in tests


def test_parse_card_recomputes_inputs_and_accepts_needs_new_check() -> None:
    raw = dict(CARDS["CA.CARS.EV_OIL_CHANGE"].raw, inputs=[])
    card = drafter.parse_card(json.dumps({"card": raw}))
    assert sorted(card.inputs) == cs.compute_inputs(card.check)
    blocked = dict(raw, check={"op": "needs_new_check", "description": "refund within 48 hours"})
    assert cs.needs_new_check(drafter.parse_card(json.dumps(blocked)).check) == ["refund within 48 hours"]
    with pytest.raises(ValueError):
        drafter.parse_card(json.dumps(dict(raw, check={"op": "made_up"})))
    with pytest.raises(json.JSONDecodeError):
        drafter.parse_card("not json")


def test_parse_tests_keeps_catalog_valid_events_only() -> None:
    events = [{"event_type": e.event_type, "occurred_at": e.occurred_at.isoformat(), "payload": e.payload}
              for e in fixtures.build({"products": [{"type": "VSC"}]})]  # fmt: skip
    bad = [
        {"event_type": "VEHICLE_SELECTED", "occurred_at": "2026-10-20T17:00:00Z", "payload": {"vin": "short"}}
    ]
    kept, dropped = drafter.parse_tests(json.dumps({"tests": [
        {"name": "good", "expected": "fire", "given": "x", "events": events},
        {"name": "bad_event", "expected": "no_fire", "events": bad},
        {"name": "bad_expected", "expected": "maybe", "events": events}]}))  # fmt: skip
    assert [t.name for t in kept] == ["good"]
    assert [d.split(":")[0] for d in dropped] == ["bad_event", "bad_expected"]


def test_event_catalog_text_lists_fields() -> None:
    text = drafter.event_catalog_text()
    assert "- VEHICLE_SELECTED: vin," in text and "fuel_type" in text and "- CONTRACT_SIGNED:" in text


def test_run_tests_with_spec_and_event_fixtures() -> None:
    f = CARDS["CA.CARS.EV_OIL_CHANGE"]
    spec = next(t.spec for t in f.tests if t.name == "ev_with_oil_change_plan")
    events = [{"event_type": e.event_type, "occurred_at": e.occurred_at.isoformat(), "payload": e.payload}
              for e in fixtures.build(spec or {})]  # fmt: skip
    rows = [RuleTest(id=uuid.uuid4(), name="as_spec", expected="fire", deal_fixture={"spec": spec}, origin="gold"),
            RuleTest(id=uuid.uuid4(), name="as_events", expected="fire", deal_fixture={"events": events}, origin="ai"),
            RuleTest(id=uuid.uuid4(), name="wrong", expected="no_fire", deal_fixture={"events": events}, origin="ai"),
            RuleTest(id=uuid.uuid4(), name="broken", expected="fire", deal_fixture={"events": [{"event_type": "X"}]}, origin="ai")]  # fmt: skip
    results = {r["name"]: r for r in run_tests(f.card, rows)}
    assert results["as_spec"]["passed"] and results["as_events"]["passed"]
    assert not results["wrong"]["passed"] and results["broken"]["result"].startswith("error")
    assert len(fixture_events({"events": events})) == len(events)


def test_conflict_graph() -> None:
    cards = {k: f.card for k, f in CARDS.items()}
    me = "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE"
    kinds = {c.other: c.kind for c in graph.conflicts(me, cards)}
    assert kinds["CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE"] == "shared_input"
    dup = {**cards, "CA.CARS.COPY": cs.RuleCard.model_validate({**CARDS[me].raw, "rule_key": "CA.CARS.COPY"})}
    assert {c.other: c.kind for c in graph.conflicts(me, dup)}["CA.CARS.COPY"] == "duplicate"
    raw = dict(CARDS["CA.CARS.NITROGEN_LOW_PURITY"].raw)
    raw["rule_key"] = "CA.CARS.NITROGEN_OTHER"
    raw["check"] = {
        "op": "threshold",
        "path": "products[TIRE_WHEEL].coverage.nitrogen_purity_pct",
        "cmp": "<",
        "value": "90",
    }
    raw["parameters"] = {}
    other = {**cards, "CA.CARS.NITROGEN_OTHER": cs.RuleCard.model_validate(raw)}
    found = {c.other: c.kind for c in graph.conflicts("CA.CARS.NITROGEN_OTHER", other)}
    assert found["CA.CARS.NITROGEN_LOW_PURITY"] == "overlapping_threshold"
    present = dict(CARDS[me].raw, rule_key="CA.CARS.ADDON_PRESENT",
                   check={"op": "event_present", "event": {"type": "DISCLOSURE_PRESENTED",
                          "where": {"disclosure_type": "addon_not_required"}}, "before": {"type": "CONTRACT_SIGNED"}})  # fmt: skip
    contra = {**cards, "CA.CARS.ADDON_PRESENT": cs.RuleCard.model_validate(present)}
    assert {c.other: c.kind for c in graph.conflicts("CA.CARS.ADDON_PRESENT", contra)}[me] == "contradiction"


class _Session:
    """Just enough of a Session for drafter._call: rows are collected, never written."""

    def __init__(self) -> None:
        self.added: list[object] = []

    def add(self, row: object) -> None:
        self.added.append(row)

    def flush(self) -> None:
        return None


def test_read_mode_without_saved_test_deals_keeps_the_draft_and_goes_on() -> None:
    from types import SimpleNamespace

    from app.rules.models import RuleVersion

    raw = dict(CARDS["CA.CARS.EV_OIL_CHANGE"].raw, title="A card whose test deals were never saved")
    out = drafter.DraftOutcome("§1784.41(b)")
    v = RuleVersion(id=uuid.uuid4(), status="draft", definition=raw)
    session = _Session()
    drafter._add_tests(
        session,  # type: ignore[arg-type]
        out,
        v,
        raw,
        chat=None,
        mode="read",
        model="stub-model",
        version=SimpleNamespace(id=uuid.uuid4()),  # type: ignore[arg-type]
        target=SimpleNamespace(id=uuid.uuid4()),  # type: ignore[arg-type]
    )
    assert out.tests_saved == 0 and out.tests_dropped[0].startswith(
        "test generation skipped: No cached answer"
    )
    assert not any(isinstance(r, RuleTest) for r in session.added)


def test_a_missing_key_still_stops_test_generation() -> None:
    from types import SimpleNamespace

    from app.rules.models import RuleVersion

    raw = CARDS["CA.CARS.EV_OIL_CHANGE"].raw
    with pytest.raises(llm.MissingApiKey):
        drafter._add_tests(
            _Session(),  # type: ignore[arg-type]
            drafter.DraftOutcome("§1784.41(b)"),
            RuleVersion(id=uuid.uuid4(), status="draft", definition=raw),
            dict(raw, title="Never asked before"),
            chat=None,
            mode="off",
            model="stub-model",
            version=SimpleNamespace(id=uuid.uuid4()),  # type: ignore[arg-type]
            target=SimpleNamespace(id=uuid.uuid4()),  # type: ignore[arg-type]
        )
