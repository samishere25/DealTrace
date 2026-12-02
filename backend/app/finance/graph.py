"""How deal terms feed the payment (frontend DependencyGraph): inputs vehicle price, down payment, products, APR and
term; derived amount financed -> monthly payment -> total of payments. Node values come from the finance engine's
deal versions; the explanation says what changed between two versions and why the payment moved."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import networkx as nx

from app.core import textfmt as fmt
from app.diff.semantic_diff import version_diff
from app.events.schemas import DealVersionOut

ZERO = Decimal("0")
NODES: tuple[dict[str, str], ...] = (
    {"id": "vehicle_price", "label": "Vehicle price", "kind": "input", "unit": "money"},
    {"id": "down_payment", "label": "Down payment", "kind": "input", "unit": "money"},
    {"id": "products", "label": "Add-on products", "kind": "input", "unit": "money"},
    {"id": "apr", "label": "APR", "kind": "input", "unit": "percent"},
    {"id": "term_months", "label": "Term", "kind": "input", "unit": "months"},
    {"id": "amount_financed", "label": "Amount financed", "kind": "derived", "unit": "money"},
    {"id": "monthly_payment", "label": "Monthly payment", "kind": "derived", "unit": "money"},
    {"id": "total_of_payments", "label": "Total of payments", "kind": "derived", "unit": "money"},
)
EDGES: tuple[dict[str, str], ...] = (
    {"from": "vehicle_price", "to": "amount_financed"}, {"from": "down_payment", "to": "amount_financed"},
    {"from": "products", "to": "amount_financed"}, {"from": "amount_financed", "to": "monthly_payment"},
    {"from": "apr", "to": "monthly_payment"}, {"from": "term_months", "to": "monthly_payment"},
    {"from": "monthly_payment", "to": "total_of_payments"}, {"from": "term_months", "to": "total_of_payments"},
)  # fmt: skip
INPUTS = ("vehicle_price", "down_payment", "products", "apr", "term_months")
_LABEL = {n["id"]: n["label"] for n in NODES}
_UNIT = {n["id"]: n["unit"] for n in NODES}


def topological_order() -> list[str]:
    """NetworkX topological sort; ties keep declaration order so the result is stable (raises on a cycle)."""
    g = nx.DiGraph()
    g.add_nodes_from(n["id"] for n in NODES)
    g.add_edges_from((e["from"], e["to"]) for e in EDGES)
    rank = {n["id"]: i for i, n in enumerate(NODES)}
    return list(nx.lexicographical_topological_sort(g, key=lambda n: rank[n]))


def _d(v: Any) -> Decimal:
    return Decimal(str(v)) if v is not None else ZERO


def values_of(v: DealVersionOut) -> dict[str, Decimal]:
    return {
        "vehicle_price": _d(v.vehicle_price), "down_payment": _d(v.down_payment),
        "products": sum((p.price for p in v.products), ZERO), "apr": _d(v.apr), "term_months": _d(v.term_months),
        "amount_financed": _d(v.amount_financed), "monthly_payment": _d(v.monthly_payment),
        "total_of_payments": _d(v.total_of_payments),
    }  # fmt: skip


def _node(node: str, value: Decimal) -> str:
    unit = _UNIT[node]
    if unit == "percent":
        return fmt.apr(value)
    if unit == "months":
        return f"{int(value)} months"
    return fmt.money(value)


def payment_headline(frm: DealVersionOut, to: DealVersionOut, baseline: DealVersionOut | None = None) -> str:
    base = baseline or frm
    a, b = values_of(frm), values_of(to)
    pay = b["monthly_payment"] - a["monthly_payment"]
    if pay == 0:
        return f"Payment did not change between v{frm.version} and v{to.version}."
    rose = pay > 0
    causes: list[str] = []
    if b["term_months"] != a["term_months"] and (b["term_months"] > a["term_months"]) != rose:
        word = "rose" if b["term_months"] > a["term_months"] else "fell"
        causes.append(f"the term {word} from {int(a['term_months'])} to {int(b['term_months'])} months")
    if b["apr"] != a["apr"] and (b["apr"] > a["apr"]) == rose:
        word = "rose" if b["apr"] > a["apr"] else "fell"
        causes.append(f"the APR {word} from {fmt.apr(a['apr'])} to {fmt.apr(b['apr'])}")
    products = b["products"] - a["products"]
    other = b["amount_financed"] - a["amount_financed"] - products
    if products != 0 and (products > 0) == rose:
        causes.append(
            f"{fmt.money(abs(products))} of products {'was added' if products > 0 else 'was removed'}"
        )
    if other != 0 and (other > 0) == rose:
        causes.append(f"the amount financed {'rose' if other > 0 else 'fell'} by {fmt.money(abs(other))} "
                      "from the price, down payment or trade-in")  # fmt: skip
    even = ""
    if not rose:
        base_codes = {p.code for p in base.products}
        since_quote = sum((p.price for p in to.products if p.code not in base_codes), ZERO)
        added = products if products > 0 else since_quote
        if added > 0:
            even = f", even though {fmt.money(added)} of products was added"
    because = f" because {fmt.join_and(causes)}" if causes else ""
    return f"Payment {'rose' if rose else 'fell'} {fmt.money(abs(pay))}{because}{even}."


def explain(
    frm: DealVersionOut, to: DealVersionOut, baseline: DealVersionOut | None = None
) -> dict[str, Any]:
    before, after = values_of(frm), values_of(to)
    trade_changed = frm.trade_in_value != to.trade_in_value or frm.trade_in_payoff != to.trade_in_payoff
    changed = [n for n in INPUTS if before[n] != after[n]]
    affected = [n for n in topological_order() if n not in INPUTS and before[n] != after[n]]
    diff = version_diff(frm, to)
    sentences: list[str] = []
    for n in changed:
        if n == "products":
            parts = [
                f"added {fmt.lower_first(p['name'])} ({fmt.money(p['price'])})"
                for p in diff["products_added"]
            ]
            parts += [
                f"removed {fmt.lower_first(p['name'])} ({fmt.money(p['price'])})"
                for p in diff["products_removed"]
            ]
            parts += [f"repriced {fmt.lower_first(p['name'])} ({fmt.signed_money(p['price_delta'])})"
                      for p in diff["products_changed"]]  # fmt: skip
            tail = f": {', '.join(parts)}" if parts else ""
            sentences.append(
                f"Add-on products went from {fmt.money(before['products'])} to {fmt.money(after['products'])}{tail}."
            )
        else:
            sentences.append(f"{_LABEL[n]} changed from {_node(n, before[n])} to {_node(n, after[n])}.")
    if trade_changed:
        sentences.append(
            f"Trade-in changed from {fmt.money(_d(frm.trade_in_value))} value / {fmt.money(_d(frm.trade_in_payoff))} payoff "
            f"to {fmt.money(_d(to.trade_in_value))} / {fmt.money(_d(to.trade_in_payoff))}."
        )
    for n, label in (("amount_financed", "Amount financed"), ("monthly_payment", "Monthly payment"),
                     ("total_of_payments", "Total of payments")):  # fmt: skip
        if before[n] != after[n]:
            sentences.append(f"{label} moved from {fmt.money(before[n])} to {fmt.money(after[n])} "
                             f"({fmt.signed_money(after[n] - before[n])}).")  # fmt: skip
    if not changed and not trade_changed:
        summary = f"No deal terms changed between v{frm.version} and v{to.version}."
    else:
        pay = after["monthly_payment"] - before["monthly_payment"]
        top = after["total_of_payments"] - before["total_of_payments"]
        pay_part = ("the monthly payment did not change" if pay == 0
                    else f"the monthly payment {'rose' if pay > 0 else 'fell'} by {fmt.money(abs(pay))}")  # fmt: skip
        top_part = ("the total of payments did not change" if top == 0
                    else f"the total of payments {'rose' if top > 0 else 'fell'} by {fmt.money(abs(top))}")  # fmt: skip
        summary = f"From v{frm.version} to v{to.version}, {pay_part} and {top_part}."
    return {"changed_inputs": changed, "affected": affected, "before": before, "after": after, "sentences": sentences,
            "summary": summary, "headline": payment_headline(frm, to, baseline)}  # fmt: skip


def dependency_graph(
    deal_id: str, versions: Sequence[DealVersionOut], from_version: int, to_version: int
) -> dict[str, Any]:
    by_no = {v.version: v for v in versions}
    frm, to = by_no[from_version], by_no[to_version]
    return {"deal_id": deal_id, "from_version": from_version, "to_version": to_version, "nodes": list(NODES),
            "edges": list(EDGES), "order": topological_order(),
            "explanation": explain(frm, to, versions[0] if versions else None)}  # fmt: skip
