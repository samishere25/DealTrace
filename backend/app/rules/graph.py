"""NetworkX rule graph for conflicts (spec 11.5 step 5).

Nodes are rule versions and the data paths they read; an edge joins a version to each path. Versions that share a path
are compared:
  duplicate              the same check tree (canonical hash)
  overlapping_threshold  a threshold on the same path and comparison with a different value
  contradiction          one requires an event (event_present) that the other requires to be absent (event_absent)
  shared_input           any other shared path (informational)
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import networkx as nx

from app.events.canonical import canonical_hash
from app.rules import card_schema as cs

IGNORED_PATHS = {"events.CONTRACT_SIGNED"}  # nearly every card reads the signing event


@dataclass(frozen=True)
class Conflict:
    other: str
    kind: str
    explanation: str


def _walk(check: Any) -> list[Any]:
    out = [check]
    if isinstance(check, cs.All | cs.AnyOf):
        for c in check.of:
            out += _walk(c)
    elif isinstance(check, cs.Not):
        out += _walk(check.item)
    return out


def _thresholds(card: cs.RuleCard) -> dict[tuple[str, str], str]:
    return {(n.path, n.cmp): str(n.value.param if isinstance(n.value, cs.ParamRef) else n.value)
            for n in _walk(card.check) if isinstance(n, cs.Threshold)}  # fmt: skip


def _events(card: cs.RuleCard, op: type[cs.EventPresent] | type[cs.EventAbsent]) -> set[str]:
    return {canonical_hash(n.event.model_dump(mode="json")) for n in _walk(card.check)
            if isinstance(n, cs.EventPresent | cs.EventAbsent) and isinstance(n, op)}  # fmt: skip


def build(cards: dict[str, cs.RuleCard]) -> nx.Graph:
    g = nx.Graph()
    for key, card in cards.items():
        g.add_node(("rule", key))
        for path in cs.compute_inputs(card.check):
            if path not in IGNORED_PATHS:
                g.add_edge(("rule", key), ("path", path))
    return g


def conflicts(target: str, cards: dict[str, cs.RuleCard]) -> list[Conflict]:
    """Conflicts of cards[target] with every other card in `cards`."""
    g = build(cards)
    me = cards[target]
    mine_hash = canonical_hash(me.model_dump(mode="json")["check"])
    neighbours: set[str] = set()
    for path in g.neighbors(("rule", target)):
        neighbours |= {n[1] for n in g.neighbors(path) if n[0] == "rule" and n[1] != target}
    others: Iterable[str] = sorted(neighbours | {k for k in cards if k != target and
                                                 canonical_hash(cards[k].model_dump(mode="json")["check"]) == mine_hash})  # fmt: skip
    out = []
    for key in others:
        other = cards[key]
        if canonical_hash(other.model_dump(mode="json")["check"]) == mine_hash:
            out.append(Conflict(key, "duplicate", "Same check tree."))
            continue
        a, b = _thresholds(me), _thresholds(other)
        overlap = [p for p in a if p in b and a[p] != b[p]]
        if overlap:
            path, cmp = overlap[0]
            out.append(
                Conflict(
                    key,
                    "overlapping_threshold",
                    f"Both test {path} {cmp}, with {a[overlap[0]]} and {b[overlap[0]]}.",
                )
            )
            continue
        if _events(me, cs.EventPresent) & _events(other, cs.EventAbsent) or _events(
            me, cs.EventAbsent
        ) & _events(other, cs.EventPresent):
            out.append(
                Conflict(key, "contradiction", "One requires an event that the other requires to be absent.")
            )
            continue
        shared = sorted(
            set(cs.compute_inputs(me.check)) & set(cs.compute_inputs(other.check)) - IGNORED_PATHS
        )
        out.append(Conflict(key, "shared_input", f"Both read {', '.join(shared)}."))
    return out
