"""Deal context and data-path resolution for rule checks (spec 9.2).

Paths: state.<field> (deal state at the evaluated version), computed.<field> (finance engine), products[<TYPE>].<field>
(current products), events.<EVENT_TYPE> (event stream), benefit.<product>.<metric> (simulators),
ml.price_outlier.<TYPE>.percentile (active Isolation Forest) and param.<name> (the card's parameters).

Two kinds of "nothing": ABSENT means the thing does not exist on the deal (no GAP product), so a condition about it
cannot hold; MISSING means the data that should be there is not (a GAP with no book value), so the answer is
unknown and the rule reports insufficient_data.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.rules.card_schema import Selector


class _Sentinel:
    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return self.name


ABSENT = _Sentinel("ABSENT")
MISSING = _Sentinel("MISSING")
_PRODUCT = re.compile(r"^products\[([A-Z_]+)\](?:\.(.+))?$")


@dataclass(frozen=True)
class Event:
    seq: int
    type: str
    payload: dict[str, Any]
    occurred_at: datetime
    id: str | None = None


@dataclass
class DealContext:
    state: dict[str, Any]
    computed: dict[str, Any]
    events: list[Event]
    versions: list[tuple[int, dict[str, Any]]] = field(default_factory=list)  # (seq, state after that event)
    params: dict[str, Any] = field(default_factory=dict)
    dealer_state: str = "CA"
    benefit: Callable[[str], dict[str, Any] | None] = lambda _p: None
    outlier: Callable[[str], Decimal | None] = lambda _t: None

    # --- paths ---------------------------------------------------------------------------------------
    def products_of(self, product_type: str) -> list[dict[str, Any]]:
        return [p for p in self.state.get("products", {}).values() if p.get("product_type") == product_type]

    def resolve(self, path: str, state: dict[str, Any] | None = None) -> Any:
        s = self.state if state is None else state
        if path.startswith("state."):
            return _dig(s, path[6:].split("."))
        if path.startswith("computed."):
            return _dig(self.computed, path[9:].split("."))
        if path.startswith("param."):
            return self.params.get(path[6:], MISSING)
        m = _PRODUCT.match(path)
        if m:
            found = [p for p in s.get("products", {}).values() if p.get("product_type") == m.group(1)]
            if not found:
                return ABSENT
            return found[0] if m.group(2) is None else _dig(found[0], m.group(2).split("."))
        if path.startswith("benefit."):
            _, product, metric = path.split(".", 2)
            sim = self.benefit(product)
            if sim is None:
                return MISSING
            return _dig(sim, metric.split("."))
        if path.startswith("ml.price_outlier."):
            parts = path.split(".")
            v = self.outlier(parts[2])
            return MISSING if v is None else v
        if path.startswith("events."):
            return [e for e in self.events if e.type == path[7:]]
        raise ValueError(f"unknown data path {path!r}")

    # --- events --------------------------------------------------------------------------------------
    def matching(self, sel: Selector) -> list[Event]:
        """Events of the selector's type whose payload matches every `where` entry. Keys may be dotted
        (consent.method); a missing key matches None."""
        return [e for e in self.events
                if e.type == sel.type and all(_eq(_payload_value(e.payload, k), v) for k, v in sel.where.items())]  # fmt: skip

    def select(self, sel: Selector, default_nth: str = "first") -> Event | None:
        found = self.matching(sel)
        if not found:
            return None
        return found[-1] if (sel.nth or default_nth) == "last" else found[0]

    def state_at(self, seq: int) -> dict[str, Any] | None:
        chosen = None
        for s, st in self.versions:
            if s <= seq:
                chosen = st
        return chosen


def _payload_value(payload: dict[str, Any], key: str) -> Any:
    cur: Any = payload
    for k in key.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def _dig(obj: Any, keys: list[str]) -> Any:
    cur = obj
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return MISSING
        cur = cur[k]
        if cur is None:
            return MISSING
    return cur


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or bool(a == b)
    na, nb = as_number(a), as_number(b)
    if na is not None and nb is not None:
        return na == nb
    return bool(a == b)


def as_number(v: Any) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, Decimal):
        return v
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, str):
        try:
            return Decimal(v)
        except InvalidOperation:
            return None
    return None


def compare(a: Any, cmp: str, b: Any) -> bool:
    na, nb = as_number(a), as_number(b)
    if na is not None and nb is not None:
        x: Any = na
        y: Any = nb
    else:
        x, y = a, b
        if cmp not in ("==", "!="):
            raise TypeError(f"cannot order {a!r} and {b!r}")
    if cmp == "==":
        return _eq(x, y)
    if cmp == "!=":
        return not _eq(x, y)
    if cmp == "<":
        return bool(x < y)
    if cmp == "<=":
        return bool(x <= y)
    if cmp == ">":
        return bool(x > y)
    return bool(x >= y)
