"""Semantic diff with monthly and total effects (spec 10.2).

Two deal states are compared on the fields that move money: vehicle price, fees (keyed by fee code), products
(keyed by product id), APR, term and down payment. Each change carries the event that made it and its effect,
measured by re-running the finance engine on the base deal with only that change applied, so the reviewer sees
what each change cost the customer per month and in total.

version_diff builds the frontend's VersionDiff from two material versions.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from app.events.projector import finance_inputs
from app.events.schemas import FRONTEND_PRODUCT_CODE, PRODUCT_NAMES, DealVersionOut
from app.finance.calc import FinanceInputs, compute

ChangeKind = Literal[
    "price_changed", "product_added", "product_removed", "product_price_changed", "rate_changed", "term_changed",
    "fee_added", "fee_changed", "down_payment_changed",
]  # fmt: skip
ZERO = Decimal("0")
_SCALARS: tuple[tuple[str, ChangeKind], ...] = (
    ("vehicle_price", "price_changed"), ("finance.apr", "rate_changed"), ("finance.term_months", "term_changed"),
    ("finance.down_payment", "down_payment_changed"),
)  # fmt: skip


@dataclass(frozen=True)
class Change:
    kind: ChangeKind
    path: str
    from_: Any
    to: Any
    seq: int | None
    event_id: str | None
    after_price_accepted: bool
    monthly_effect: Decimal | None
    total_effect: Decimal | None

    def as_dict(self) -> dict[str, Any]:
        def s(v: Any) -> Any:
            return format(v, "f") if isinstance(v, Decimal) else v

        return {"kind": self.kind, "path": self.path, "from": s(self.from_), "to": s(self.to), "seq": self.seq,
                "event_id": self.event_id, "after_price_accepted": self.after_price_accepted,
                "monthly_effect": s(self.monthly_effect), "total_effect": s(self.total_effect)}  # fmt: skip


def _get(state: dict[str, Any], path: str) -> Any:
    cur: Any = state
    for k in path.split("."):
        cur = cur.get(k) if isinstance(cur, dict) else None
    return cur


def _effect(
    base: FinanceInputs | None, changed: FinanceInputs | None
) -> tuple[Decimal | None, Decimal | None]:
    if base is None or changed is None:
        return None, None
    a, b = compute(base), compute(changed)
    monthly = (
        b.monthly_payment - a.monthly_payment
        if a.monthly_payment is not None and b.monthly_payment is not None
        else None
    )
    total = (b.total_of_payments - a.total_of_payments
             if a.total_of_payments is not None and b.total_of_payments is not None else None)  # fmt: skip
    return monthly, total


def _changed_seq(versions: Sequence[tuple[int, dict[str, Any]]], path: str, lo: int, hi: int) -> int | None:
    """The last event in (lo, hi] that changed the value at path."""
    found, prev = None, None
    for seq, st in versions:
        v = _get(st, path)
        if lo < seq <= hi and prev is not None and v != prev[1]:
            found = seq
        prev = (seq, v)
    return found


def semantic_diff(
    base: dict[str, Any], target: dict[str, Any], *, versions: Sequence[tuple[int, dict[str, Any]]] = (),
    event_ids: dict[int, str] | None = None,
) -> list[Change]:  # fmt: skip
    """Changes from base to target. versions (seq, state after the event) locate the event behind each change."""
    ids = event_ids or {}
    lo, hi = int(base.get("last_seq") or 0), int(target.get("last_seq") or 0)
    accepted = (target.get("price_accepted") or {}).get("seq")
    inputs = finance_inputs(base) if base.get("vehicle_price") is not None else None
    out: list[Change] = []

    def add(
        kind: ChangeKind, path: str, frm: Any, to: Any, seq: int | None, changed: FinanceInputs | None
    ) -> None:
        m, t = _effect(inputs, changed)
        out.append(Change(kind, path, frm, to, seq, ids.get(seq) if seq else None,
                          bool(accepted is not None and seq is not None and seq > accepted), m, t))  # fmt: skip

    for path, kind in _SCALARS:
        frm, to = _get(base, path), _get(target, path)
        if frm == to:
            continue
        changed = None
        if inputs is not None and to is not None:
            field = {"vehicle_price": "vehicle_price", "finance.apr": "apr", "finance.term_months": "term_months",
                     "finance.down_payment": "down_payment"}[path]  # fmt: skip
            value: Any = int(to) if field == "term_months" else Decimal(str(to))
            changed = dataclasses.replace(inputs, **{field: value})
        add(kind, path, frm, to, _changed_seq(versions, path, lo, hi), changed)

    bf, tf = base.get("fees", {}), target.get("fees", {})
    for code in sorted(set(bf) | set(tf)):
        if bf.get(code) == tf.get(code):
            continue
        delta = Decimal(str(tf.get(code) or 0)) - Decimal(str(bf.get(code) or 0))
        changed = dataclasses.replace(inputs, fees_total=inputs.fees_total + delta) if inputs else None
        fee_kind: ChangeKind = "fee_added" if code not in bf else "fee_changed"
        add(
            fee_kind,
            f"fees.{code}",
            bf.get(code),
            tf.get(code),
            _changed_seq(versions, f"fees.{code}", lo, hi),
            changed,
        )

    bp, tp = base.get("products", {}), target.get("products", {})
    for pid in sorted(set(bp) | set(tp), key=lambda k: (tp.get(k) or bp.get(k) or {}).get("added_seq", 0)):
        b, t = bp.get(pid), tp.get(pid)
        if b is None and t is not None:
            price = Decimal(t["price"])
            changed = (
                dataclasses.replace(inputs, products_total=inputs.products_total + price) if inputs else None
            )
            add("product_added", f"products.{pid}", None, t["price"], t.get("added_seq"), changed)
        elif b is not None and t is None:
            price = Decimal(b["price"])
            removed_seq = (target.get("removed_products", {}).get(pid) or {}).get("removed_seq")
            changed = (
                dataclasses.replace(inputs, products_total=inputs.products_total - price) if inputs else None
            )
            add("product_removed", f"products.{pid}", b["price"], None, removed_seq, changed)
        elif b is not None and t is not None and b["price"] != t["price"]:
            delta = Decimal(t["price"]) - Decimal(b["price"])
            changed = (
                dataclasses.replace(inputs, products_total=inputs.products_total + delta) if inputs else None
            )
            add("product_price_changed", f"products.{pid}.price", b["price"], t["price"],
                _changed_seq(versions, f"products.{pid}.price", lo, hi), changed)  # fmt: skip
    return out


# --- frontend VersionDiff --------------------------------------------------------------------------------

DIFF_FIELDS: tuple[tuple[str, str, Literal["money", "percent", "months"]], ...] = (
    ("vehicle_price", "Vehicle price", "money"), ("down_payment", "Down payment", "money"),
    ("trade_in_value", "Trade-in value", "money"), ("trade_in_payoff", "Trade-in payoff", "money"),
    ("amount_financed", "Amount financed", "money"), ("apr", "APR", "percent"), ("term_months", "Term", "months"),
    ("monthly_payment", "Monthly payment", "money"), ("total_of_payments", "Total of payments", "money"),
)  # fmt: skip


def _num(v: Any) -> Decimal:
    return Decimal(str(v)) if v is not None else ZERO


def _terms(p: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"price": p.price, "term_months": p.term_months or 0}
    if p.max_miles is not None:
        out["max_miles"] = p.max_miles
    return out


def version_diff(frm: DealVersionOut, to: DealVersionOut, deal_id: str | None = None) -> dict[str, Any]:
    """The frontend lib/diff.ts result, computed on the server (product codes are the frontend codes)."""
    changes = []
    for field, label, kind in DIFF_FIELDS:
        before, after = getattr(frm, field), getattr(to, field)
        if before == after:
            continue
        b, a = _num(before), _num(after)
        delta: Decimal | int
        if kind == "months":
            delta = int(a - b)
        elif kind == "percent":
            delta = (a - b).quantize(Decimal("0.001"))
        else:
            delta = (a - b).quantize(Decimal("0.01"))
        changes.append({"field": field, "label": label, "kind": kind, "before": before or 0, "after": after or 0,
                        "delta": delta})  # fmt: skip

    def summary(p: Any) -> dict[str, Any]:
        return {"code": p.code, "name": p.name, **_terms(p)}

    before_by = {p.code: p for p in frm.products}
    after_by = {p.code: p for p in to.products}
    added = [summary(p) for p in to.products if p.code not in before_by]
    removed = [summary(p) for p in frm.products if p.code not in after_by]
    repriced = []
    for p in to.products:
        old = before_by.get(p.code)
        if old is None or _terms(old) == _terms(p):
            continue
        repriced.append({"code": p.code, "name": p.name, "before": _terms(old), "after": _terms(p),
                         "price_delta": (p.price - old.price).quantize(Decimal("0.01"))})  # fmt: skip
    return {
        "deal_id": deal_id, "from_version": frm.version, "to_version": to.version,
        "from_created_at": frm.created_at, "to_created_at": to.created_at,
        "changes": changes, "products_added": added, "products_removed": removed, "products_changed": repriced,
        "has_changes": bool(changes or added or removed or repriced),
    }  # fmt: skip


def product_label(product_type: str) -> tuple[str, str]:
    return FRONTEND_PRODUCT_CODE.get(product_type, product_type), PRODUCT_NAMES.get(
        product_type, product_type
    )
