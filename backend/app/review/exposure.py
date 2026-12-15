"""Net refund exposure: each dollar counted once.

The plain refund exposure of a deal is the sum over its open findings. That is an upper bound, because two findings can
point at the same dollars: "lower payment without the warning" and "term changed without a reason" both claim the
whole finance charge, and "service contract overlaps the warranty" claims a product that "add-ons after the terms were
accepted" already counts.

Every rule card says where its dollars come from (`exposure.path`), so findings are grouped into pools of the same
dollars and each pool is counted once:

  products        union of the flagged products; state.products_total covers every product
  finance charge  counted once
  fees            counted once
  vehicle price   counted once (a cancelled purchase)
  payment change  computed.total_of_payments_change_since_v1 is added principal plus added interest, so it overlaps
                  products + finance charge: the larger of the two is kept, never both
  anything else   its own pool, so an unfamiliar path is never dropped

net = max(products + finance charge, payment change) + fees + vehicle price + other pools. Pure arithmetic in Decimal.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

ZERO = Decimal("0.00")
_PRODUCT = re.compile(r"^products\[([A-Z_]+)\]\.price$")

POOL_LABELS = {
    "products": "Add-on products",
    "finance_charge": "Finance charge",
    "payment_change": "Change in total of payments",
    "fees": "Fees",
    "vehicle_price": "Vehicle price",
}


@dataclass(frozen=True)
class Claim:
    """One open finding's exposure and the card path it comes from."""

    finding_id: str
    path: str | None
    amount: Decimal


@dataclass
class Pool:
    pool: str
    label: str
    amount: Decimal
    findings: list[str] = field(default_factory=list)
    counted: bool = True  # False when a larger, overlapping pool already covers these dollars


@dataclass
class NetExposure:
    net: Decimal
    upper_bound: Decimal
    pools: list[Pool]


def pool_of(path: str | None) -> str:
    """Which pool of dollars a card's exposure path belongs to."""
    if not path:
        return "other"
    if path == "state.products_total" or _PRODUCT.match(path):
        return "products"
    return {
        "computed.finance_charge": "finance_charge",
        "computed.total_of_payments_change_since_v1": "payment_change",
        "state.fees_total": "fees",
        "state.vehicle_price": "vehicle_price",
    }.get(path, f"other:{path}")


def net_exposure(claims: list[Claim]) -> NetExposure:
    upper = sum((c.amount for c in claims), ZERO)
    by_pool: dict[str, list[Claim]] = defaultdict(list)
    for c in claims:
        if c.amount > 0:
            by_pool[pool_of(c.path)].append(c)

    amounts: dict[str, Decimal] = {}
    for name, items in by_pool.items():
        if name == "products":
            whole = max((c.amount for c in items if c.path == "state.products_total"), default=ZERO)
            each: dict[str, Decimal] = {}
            for c in items:
                m = _PRODUCT.match(c.path or "")
                if m:
                    each[m.group(1)] = max(each.get(m.group(1), ZERO), c.amount)
            amounts[name] = max(whole, sum(each.values(), ZERO))
        else:
            amounts[name] = max(c.amount for c in items)

    products, finance = amounts.get("products", ZERO), amounts.get("finance_charge", ZERO)
    change = amounts.get("payment_change", ZERO)
    change_wins = change > products + finance
    core = change if change_wins else products + finance
    rest = sum(
        (v for k, v in amounts.items() if k not in ("products", "finance_charge", "payment_change")), ZERO
    )

    pools = [
        Pool(
            pool=name,
            label=POOL_LABELS.get(name, name.removeprefix("other:")),
            amount=amounts[name].quantize(Decimal("0.01")),
            findings=sorted(c.finding_id for c in items),
            counted=(name == "payment_change") == change_wins
            if name in ("products", "finance_charge", "payment_change")
            else True,
        )
        for name, items in sorted(by_pool.items(), key=lambda kv: -amounts[kv[0]])
    ]
    return NetExposure(
        net=(core + rest).quantize(Decimal("0.01")), upper_bound=upper.quantize(Decimal("0.01")), pools=pools
    )


__all__ = ["POOL_LABELS", "Claim", "NetExposure", "Pool", "net_exposure", "pool_of"]
