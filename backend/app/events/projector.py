"""Pure projector: apply(state, event) -> new state, plus finance values and the material version (spec 5.2).

State is plain JSON (money and rates as strings), so it can be stored in deal_versions.state and hashed.

Material version rule (spec 13: the frontend's v1, v2, v3 are material versions, not single events):
  * Before the price is accepted the deal is quoting: version 0.
  * PRICE_ACCEPTED opens version 1. Finance terms proposed right after it complete version 1.
  * After that, an event that changes price, fees, products, rate, term or down payment opens a new version,
    unless the previous material change was of the same kind (several products added from one menu are one
    version). Events that change none of those never open a version.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.benefit.warranty import warranty_left
from app.core.clock import isoformat_z
from app.core.money import money_str, rate_str
from app.finance.calc import FinanceInputs, compute

State = dict[str, Any]
PT = ZoneInfo("America/Los_Angeles")

# Which material "kind" each event belongs to; agreement covers acceptance and the first finance terms.
MATERIAL_KIND: dict[str, str] = {
    "PRICE_QUOTED": "agreement",
    "PRICE_ACCEPTED": "agreement",
    "FINANCE_TERMS_PROPOSED": "agreement",
    "RATE_CHANGED": "rate",
    "TERM_CHANGED": "term",
    "DOWN_PAYMENT_CHANGED": "down_payment",
    "FEE_ADDED": "fee",
    "FEE_CHANGED": "fee",
    "PRODUCT_ADDED": "product",
    "PRODUCT_PRICE_CHANGED": "product",
    "PRODUCT_REMOVED": "product",
}
IN_FINANCE_EVENTS = {
    "FINANCE_TERMS_PROPOSED", "CREDIT_APP_SUBMITTED", "LENDER_DECISION", "PRODUCT_MENU_PRESENTED",
    "TERMS_ACCEPTED", "PRODUCT_ADDED",
}  # fmt: skip


@dataclass(frozen=True)
class ProjectorEvent:
    seq: int
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime
    event_id: str | None = None


@dataclass(frozen=True)
class Projection:
    state: State
    computed: dict[str, str | None]
    version_no: int


def empty_state(tax_rate: Decimal = Decimal("0")) -> State:
    return {
        "deal_number": None, "dealer_id": None, "channel": None, "salesperson_ref": None,
        "customer_initials": None, "state_code": None, "tax_rate": rate_str(tax_rate),
        "status": "open", "vehicle": None, "trade_in": None,
        "vehicle_price": None, "fees": {}, "quoted_total": None,
        "price_accepted": None, "terms_accepted": None,
        "finance": {"apr": None, "term_months": None, "down_payment": "0.00", "lender_ref": None},
        "credit_apps": [], "lender_decisions": [], "menu": None, "products": {}, "removed_products": {}, "declined": [],
        "disclosures": [], "documents": [], "notes": [], "contract": None, "cancellation": None, "unwound": None,
        "apr": None, "term_months": None, "down_payment": "0.00", "products_total": None, "fees_total": None,
        "total_price": None,
        "last_seq": 0, "last_event_type": None, "last_event_at": None,
        "version_no": 0, "material_kind": None,
    }  # fmt: skip


def _d(value: str | None) -> Decimal:
    return Decimal(value) if value is not None else Decimal("0")


def finance_inputs(state: State) -> FinanceInputs | None:
    if state["vehicle_price"] is None:
        return None
    fin = state["finance"]
    trade = state["trade_in"] or {}
    vehicle = state["vehicle"] or {}
    return FinanceInputs(
        vehicle_price=_d(state["vehicle_price"]),
        fees_total=sum((_d(v) for v in state["fees"].values()), Decimal("0")),
        tax_rate=_d(state["tax_rate"]),
        products_total=sum((_d(p["price"]) for p in state["products"].values()), Decimal("0")),
        down_payment=_d(fin["down_payment"]),
        trade_acv=_d(trade.get("acv")),
        trade_payoff=_d(trade.get("payoff")),
        apr=Decimal(fin["apr"]) if fin["apr"] is not None else None,
        term_months=fin["term_months"],
        book_value=Decimal(vehicle["book_value"]) if vehicle.get("book_value") else None,
    )


def computed_values(state: State) -> dict[str, str | None]:
    inputs = finance_inputs(state)
    empty: dict[str, str | None] = {
        "sales_tax": None, "amount_financed": None, "monthly_payment": None, "total_of_payments": None,
        "finance_charge": None, "ltv": None, "total_price": None, "products_total": None, "fees_total": None,
    }  # fmt: skip
    if inputs is None:
        return empty
    result = compute(inputs)
    out: dict[str, str | None] = {**empty, **result.as_strings()}
    out["fees_total"] = money_str(inputs.fees_total)
    out["products_total"] = money_str(inputs.products_total)
    out["total_price"] = money_str(
        inputs.vehicle_price + inputs.fees_total + result.sales_tax + inputs.products_total
    )
    return out


def _material_snapshot(state: State) -> tuple[Any, ...]:
    fin = state["finance"]
    return (
        state["vehicle_price"],
        tuple(sorted(state["fees"].items())),
        tuple(sorted((pid, p["price"]) for pid, p in state["products"].items())),
        fin["apr"],
        fin["term_months"],
        fin["down_payment"],
    )


def _fees_dict(fees: list[dict[str, str]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in fees:
        out[f["code"]] = money_str(_d(out.get(f["code"])) + Decimal(f["amount"]))
    return out


def apply(state: State, event: ProjectorEvent) -> Projection:
    """Apply one validated catalog event (payload in its stored JSON form). Never mutates the input."""
    s = copy.deepcopy(state)
    p = event.payload
    at = isoformat_z(event.occurred_at)
    t = event.event_type
    before = _material_snapshot(s)

    if t == "DEAL_CREATED":
        s.update(deal_number=p["deal_number"], dealer_id=p["dealer_id"], channel=p["channel"],
                 salesperson_ref=p["salesperson_ref"], status="open")  # fmt: skip
    elif t == "CUSTOMER_ATTACHED":
        s.update(customer_initials=p["customer_initials"], state_code=p["state_code"])
    elif t == "VEHICLE_SELECTED":
        s["vehicle"] = dict(p)
        # Rule cards read state.vehicle.warranty_basic_remaining_months (the basic warranty left on the day selected).
        s["vehicle"]["warranty_basic_remaining_months"] = warranty_left(
            p, event.occurred_at.astimezone(PT).date()
        ).months
        if p.get("condition") == "new" and p.get("history") is None:
            # A new vehicle has no prior crash, flood or mechanical history: record that as false, not unknown.
            s["vehicle"]["history"] = {
                "prior_crash": False,
                "prior_flood": False,
                "prior_mechanical_issue": False,
            }
    elif t == "TRADE_IN_ADDED":
        s["trade_in"] = {"acv": p["acv"], "payoff": p["payoff"]}
    elif t == "PRICE_QUOTED":
        if p.get("sales_tax_rate") is not None:
            s["tax_rate"] = p["sales_tax_rate"]
        s["vehicle_price"] = p["vehicle_price"]
        s["fees"] = _fees_dict(p["fees"])
        s["quoted_total"] = p["total_price"]
    elif t == "PRICE_ACCEPTED":
        if p.get("sales_tax_rate") is not None:
            s["tax_rate"] = p["sales_tax_rate"]
        s["vehicle_price"] = p["vehicle_price"]
        s["fees"] = _fees_dict(p["fees"])
        s["price_accepted"] = {"at": at, "seq": event.seq, "vehicle_price": p["vehicle_price"],
                               "total_price": p["total_price"], "acceptance_method": p["acceptance_method"]}  # fmt: skip
        if s["status"] == "open":
            s["status"] = "price_accepted"
    elif t == "TERMS_ACCEPTED":
        s["terms_accepted"] = {"at": at, "seq": event.seq, **p}
    elif t == "FINANCE_TERMS_PROPOSED":
        s["finance"] = {"apr": p["apr"], "term_months": p["term_months"], "down_payment": p["down_payment"],
                        "lender_ref": p["lender_ref"]}  # fmt: skip
    elif t == "CREDIT_APP_SUBMITTED":
        s["credit_apps"].append({"at": at, "seq": event.seq, "lender_refs": p["lender_refs"]})
    elif t == "LENDER_DECISION":
        s["lender_decisions"].append({"at": at, "seq": event.seq, **p})
    elif t == "RATE_CHANGED":
        s["finance"]["apr"] = p["to"]
    elif t == "TERM_CHANGED":
        s["finance"]["term_months"] = p["to"]
    elif t == "DOWN_PAYMENT_CHANGED":
        s["finance"]["down_payment"] = p["to"]
    elif t == "FEE_ADDED":
        s["fees"][p["fee_code"]] = money_str(_d(s["fees"].get(p["fee_code"])) + Decimal(p["amount"]))
    elif t == "FEE_CHANGED":
        s["fees"][p["fee_code"]] = p["to"]
    elif t == "PRODUCT_MENU_PRESENTED":
        s["menu"] = {"at": at, "seq": event.seq, **p}
    elif t == "PRODUCT_ADDED":
        s["products"][p["product_id"]] = {**p, "added_at": at, "added_seq": event.seq}
    elif t == "PRODUCT_PRICE_CHANGED":
        if p["product_id"] in s["products"]:
            s["products"][p["product_id"]]["price"] = p["to"]
    elif t == "PRODUCT_REMOVED":
        removed = s["products"].pop(p["product_id"], None)
        if removed is not None:
            s["removed_products"][p["product_id"]] = {**removed, "removed_at": at, "removed_seq": event.seq,
                                                      "reason_code": p.get("reason_code")}  # fmt: skip
    elif t == "PRODUCT_DECLINED":
        s["declined"].append({"product_type": p["product_type"], "at": at, "seq": event.seq})
    elif t == "DISCLOSURE_PRESENTED":
        s["disclosures"].append({"at": at, "seq": event.seq, **p})
    elif t == "DOCUMENT_ATTACHED":
        s["documents"].append({"at": at, "seq": event.seq, **p})
    elif t == "NOTE_ADDED":
        s["notes"].append({"at": at, "seq": event.seq, "reason_code": p["reason_code"], "text": p["text"]})
    elif t == "CONTRACT_SIGNED":
        s["contract"] = {"at": at, "seq": event.seq, **p}
        s["status"] = "contracted"
    elif t == "CANCELLATION_REQUESTED":
        s["cancellation"] = {"at": at, "seq": event.seq, **p}
        s["status"] = "cancelled"
    elif t == "DEAL_UNWOUND":
        s["unwound"] = {"at": at, "seq": event.seq, **p}
        s["status"] = "unwound"
    else:
        raise ValueError(f"projector does not know event type {t!r}")

    if t in IN_FINANCE_EVENTS and s["status"] in ("open", "price_accepted"):
        s["status"] = "in_finance"

    _advance_version(s, t, before != _material_snapshot(s))
    s.update(last_seq=event.seq, last_event_type=t, last_event_at=at)
    computed = computed_values(s)
    # Rule cards read these as state.<field> (spec 9.2): mirror the finance terms and the totals at the top level.
    fin = s["finance"]
    s.update(apr=fin["apr"], term_months=fin["term_months"], down_payment=fin["down_payment"],
             products_total=computed["products_total"], fees_total=computed["fees_total"],
             total_price=computed["total_price"])  # fmt: skip
    return Projection(state=s, computed=computed, version_no=s["version_no"])


def _advance_version(s: State, event_type: str, changed: bool) -> None:
    if event_type == "PRICE_ACCEPTED" and s["version_no"] == 0:
        s["version_no"], s["material_kind"] = 1, "agreement"
        return
    kind = MATERIAL_KIND.get(event_type)
    if kind is None or not changed or s["price_accepted"] is None:
        return
    if kind != s["material_kind"]:
        s["version_no"] += 1
        s["material_kind"] = kind


def replay(events: list[ProjectorEvent], tax_rate: Decimal = Decimal("0")) -> list[Projection]:
    """Projections after each event, in order; used by rebuild-projections and rule tests."""
    state = empty_state(tax_rate)
    out: list[Projection] = []
    for e in events:
        proj = apply(state, e)
        out.append(proj)
        state = proj.state
    return out
