"""AI drafts compared with the gold rule cards (spec 7.4): field match and citation match per gold card. A draft is
paired with the gold card that cites the same section (or has the same rule key)."""

from __future__ import annotations

from typing import Any

from app.rules import card_schema as cs

FIELDS = ("jurisdiction", "category", "severity")


def _ops(card: cs.RuleCard) -> set[str]:
    out: set[str] = set()

    def walk(n: Any) -> None:
        out.add(str(n.op))
        for child in getattr(n, "of", []) or []:
            walk(child)
        if getattr(n, "item", None) is not None:
            walk(n.item)

    walk(card.check)
    return out


def _jaccard(a: set[str], b: set[str]) -> float:
    return round(len(a & b) / len(a | b), 4) if a | b else 1.0


def compare(draft: cs.RuleCard, gold: cs.RuleCard) -> dict[str, Any]:
    fields = {f: getattr(draft, f) == getattr(gold, f) for f in FIELDS}
    fields["applies_to"] = draft.applies_to == gold.applies_to
    d_cites = {(c.document_external_id, c.section_ref) for c in draft.citations}
    g_cites = {(c.document_external_id, c.section_ref) for c in gold.citations}
    return {
        "gold": gold.rule_key, "draft": draft.rule_key, "fields": fields,
        "field_match": round(sum(fields.values()) / len(fields), 4),
        "inputs_jaccard": _jaccard(set(draft.inputs), set(gold.inputs)),
        "ops_jaccard": _jaccard(_ops(draft), _ops(gold)),
        "citation_match": _jaccard({f"{a} {b}" for a, b in d_cites}, {f"{a} {b}" for a, b in g_cites}),
        "same_section_cited": bool(d_cites & g_cites),
    }  # fmt: skip


def pair(draft: cs.RuleCard, golds: list[cs.RuleCard]) -> cs.RuleCard | None:
    """The gold card with the same rule key, else the one sharing the most cited sections."""
    for g in golds:
        if g.rule_key == draft.rule_key:
            return g
    refs = {(c.document_external_id, c.section_ref) for c in draft.citations}
    scored = [
        (len(refs & {(c.document_external_id, c.section_ref) for c in g.citations}), i, g)
        for i, g in enumerate(golds)
    ]
    best = max(scored, key=lambda t: (t[0], -t[1]), default=None)
    return best[2] if best and best[0] > 0 else None


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        return {"pairs": 0}
    n = len(results)
    return {"pairs": n, "field_match": round(sum(r["field_match"] for r in results) / n, 4),
            "citation_match": round(sum(r["citation_match"] for r in results) / n, 4),
            "ops_jaccard": round(sum(r["ops_jaccard"] for r in results) / n, 4), "results": results}  # fmt: skip
