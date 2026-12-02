"""Gold and policy card files: {card, tests, review} plus a fixtures.yaml that writes each test as a deal spec.

Only `card` becomes a rule version. If the stored `inputs` differ from the paths the check reads, `inputs` is
regenerated from the check (never the other way round). Each test is built into events with the fixture builder
and run through the real projector and evaluator.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.rules import card_schema as cs
from app.rules import deal_context, fixtures
from app.rules.evaluator import evaluate_card, params_of

DATA = Path(__file__).resolve().parents[2] / "data"
GOLD_DIR = DATA / "gold"
POLICY_DIR = DATA / "policy_cards"
POLICY_FILE = DATA / "policies" / "DEALTRACE_POLICY_v1.md"
EXPECTED_RESULT = {"fire": "fire", "no_fire": "pass", "not_applicable": "not_applicable",
                   "insufficient_data": "insufficient_data"}  # fmt: skip


@dataclass
class CardTest:
    name: str
    expected: str
    given: str
    spec: dict[str, Any] | None


@dataclass
class CardFile:
    path: Path
    card: cs.RuleCard
    raw: dict[str, Any]
    tests: list[CardTest]
    review: dict[str, Any]
    origin_lane: str
    inputs_regenerated: bool = False
    problems: list[str] = field(default_factory=list)

    @property
    def has_placeholder(self) -> bool:
        return any("<<PASTE" in c.quote for c in self.card.citations)


@dataclass(frozen=True)
class CardTestRun:
    name: str
    expected: str
    result: str
    passed: bool
    detail: dict[str, Any]


def load_dir(directory: Path) -> list[CardFile]:
    specs: dict[str, dict[str, Any]] = (
        yaml.safe_load((directory / "fixtures.yaml").read_text(encoding="utf-8")) or {}
    )
    out = []
    for path in sorted(directory.glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        raw = dict(doc["card"])
        card = cs.RuleCard.model_validate(raw)
        computed = cs.compute_inputs(card.check)
        regenerated = sorted(card.inputs) != computed
        if regenerated:
            raw["inputs"] = computed
            card = cs.RuleCard.model_validate(raw)
        by_name = specs.get(card.rule_key, {})
        tests = [
            CardTest(t["name"], t["expected"], t.get("given", ""), by_name.get(t["name"]))
            for t in doc["tests"]
        ]
        f = CardFile(
            path, card, raw, tests, doc.get("review", {}), "policy" if card.is_policy else "law", regenerated
        )
        f.problems = [f"test {t.name} has no fixture in fixtures.yaml" for t in tests if t.spec is None]
        out.append(f)
    return out


def load_all() -> list[CardFile]:
    return load_dir(GOLD_DIR) + load_dir(POLICY_DIR)


def run_test(card: cs.RuleCard, test: CardTest) -> CardTestRun:
    if test.spec is None:
        return CardTestRun(test.name, test.expected, "error", False, {"error": "no fixture"})
    events = fixtures.build(test.spec)
    ctx, facts = deal_context.build(events, params=params_of(card))
    r = evaluate_card(card, ctx, facts)
    want = EXPECTED_RESULT.get(test.expected, test.expected)
    return CardTestRun(
        test.name, test.expected, r.result, r.result == want, {"evidence": r.evidence, "title": r.title}
    )


def run_card(f: CardFile) -> list[CardTestRun]:
    return [run_test(f.card, t) for t in f.tests]


def fixture_events(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """The stored form of a fixture (rule_tests.deal_fixture.events)."""
    return [{"seq": e.seq, "event_type": e.event_type, "payload": e.payload,
             "occurred_at": e.occurred_at.isoformat().replace("+00:00", "Z")} for e in fixtures.build(spec)]  # fmt: skip
