"""Pure builders from stored events and projections to the frontend deal shapes (no database access)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.events.schemas import (
    FRONTEND_EVENT_TYPE,
    FRONTEND_PRODUCT_CODE,
    PRODUCT_NAMES,
    VERSION_LABELS,
    DealEventOut,
    DealOut,
    DealVersionOut,
    ExposurePoolOut,
    ProductOut,
    VehicleOut,
    deal_status_label,
)
from app.review.exposure import NetExposure


@dataclass(frozen=True)
class EventRow:
    id: str
    seq: int
    event_type: str
    occurred_at: datetime
    actor_id: str
    payload: dict[str, Any]
    hash: str
    prev_hash: str


@dataclass(frozen=True)
class VersionRow:
    seq: int
    version_no: int
    state: dict[str, Any]
    computed: dict[str, Any]


def _dec(v: Any) -> Decimal | None:
    return Decimal(str(v)) if v is not None else None


def products_of(state: dict[str, Any]) -> list[ProductOut]:
    out = []
    for pid, p in sorted(state["products"].items(), key=lambda kv: kv[1].get("added_seq", 0)):
        out.append(
            ProductOut(
                code=FRONTEND_PRODUCT_CODE.get(p["product_type"], p["product_type"]),
                name=PRODUCT_NAMES.get(p["product_type"], p["product_type"]),
                provider_id=p.get("provider") or "",
                price=Decimal(p["price"]),
                term_months=p.get("term_months"),
                max_miles=p.get("term_miles"),
            )
        )
        _ = pid
    return out


def build_versions(rows: Sequence[VersionRow], events: dict[int, EventRow]) -> list[DealVersionOut]:
    """One entry per material version (version 1 and later), valued at the last event of that version."""
    first_seq: dict[int, int] = {}
    last_row: dict[int, VersionRow] = {}
    for r in sorted(rows, key=lambda r: r.seq):
        if r.version_no < 1:
            continue
        first_seq.setdefault(r.version_no, r.seq)
        last_row[r.version_no] = r
    out = []
    for v in sorted(last_row):
        r, ev = last_row[v], events[first_seq[v]]
        s, c = r.state, r.computed
        trade = s.get("trade_in") or {}
        fin = s["finance"]
        out.append(
            DealVersionOut(
                version=v,
                created_at=ev.occurred_at,
                actor_id=ev.actor_id,
                reason=ev.payload.get("reason_code"),
                vehicle_price=_dec(s["vehicle_price"]),
                down_payment=_dec(fin["down_payment"]),
                trade_in_value=_dec(trade.get("acv")) or Decimal("0"),
                trade_in_payoff=_dec(trade.get("payoff")) or Decimal("0"),
                amount_financed=_dec(c.get("amount_financed")),
                apr=float(fin["apr"]) if fin["apr"] is not None else None,
                term_months=fin["term_months"],
                monthly_payment=_dec(c.get("monthly_payment")),
                total_of_payments=_dec(c.get("total_of_payments")),
                products=products_of(s),
                label=VERSION_LABELS.get(s.get("material_kind") or "", "Deal updated"),
            )
        )
    return out


def customer_exposure(versions: Sequence[DealVersionOut]) -> Decimal:
    """How much more the customer pays in total than at the first agreed version (DATA.md: 39,402.96 - 33,984.00)."""
    totals = [v.total_of_payments for v in versions if v.total_of_payments is not None]
    if len(totals) < 2:
        return Decimal("0.00")
    return max(Decimal("0.00"), totals[-1] - totals[0])


def first_actor(events: Sequence[EventRow], event_type: str) -> str | None:
    return next((e.actor_id for e in events if e.event_type == event_type), None)


def build_deal(
    *,
    deal_number: str,
    dealer_id: str,
    customer_initials: str | None,
    status: str,
    open_findings: int,
    priority_score: Decimal | None,
    refund_exposure: Decimal,
    state: dict[str, Any],
    net: NetExposure | None = None,
    versions: list[DealVersionOut],
    events: Sequence[EventRow],
) -> DealOut:
    vehicle = state.get("vehicle") or {}
    warranty = vehicle.get("manufacturer_warranty") or {}
    approved = [d for d in state.get("lender_decisions", []) if d.get("decision") != "declined"]
    lender = approved[-1]["lender_ref"] if approved else state["finance"].get("lender_ref")
    created = next((e.occurred_at for e in events if e.event_type == "DEAL_CREATED"), events[0].occurred_at)
    initials = customer_initials or ""
    return DealOut(
        id=deal_number,
        dealer_id=dealer_id,
        customer_display=". ".join(initials) + "." if initials else "Customer",
        vehicle=VehicleOut(
            year=vehicle.get("year"),
            make=vehicle.get("make"),
            model=vehicle.get("model"),
            trim=vehicle.get("trim"),
            vin=vehicle.get("vin"),
            condition=vehicle.get("condition"),
            msrp=_dec(vehicle.get("msrp")),
            factory_warranty_months=warranty.get("months"),
            factory_warranty_miles=warranty.get("miles"),
        ),
        lender_id=lender,
        deal_date=created,
        status=deal_status_label(status, open_findings),
        fi_manager_id=first_actor(events, "FINANCE_TERMS_PROPOSED")
        or first_actor(events, "PRODUCT_MENU_PRESENTED"),
        salesperson_id=state.get("salesperson_ref"),
        versions=versions,
        current_version=versions[-1].version if versions else 0,
        risk_score=float(priority_score or 0),
        refund_exposure=refund_exposure,
        net_refund_exposure=net.net if net else refund_exposure,
        exposure_pools=[
            ExposurePoolOut(
                pool=p.pool, label=p.label, amount=p.amount, findings=p.findings, counted=p.counted
            )
            for p in (net.pools if net else [])
        ],
        customer_exposure=customer_exposure(versions),
        open_findings=open_findings,
    )


_CHANGE_FIELD = {"RATE_CHANGED": "apr", "TERM_CHANGED": "term_months", "DOWN_PAYMENT_CHANGED": "down_payment"}


def change_of(e: EventRow) -> tuple[str | None, str | None, str | None]:
    p = e.payload
    t = e.event_type
    if t in _CHANGE_FIELD:
        return _CHANGE_FIELD[t], str(p["from"]), str(p["to"])
    if t == "FEE_CHANGED":
        return f"fee:{p['fee_code']}", p["from"], p["to"]
    if t == "FEE_ADDED":
        return f"fee:{p['fee_code']}", None, p["amount"]
    if t == "PRODUCT_ADDED":
        return f"product:{FRONTEND_PRODUCT_CODE.get(p['product_type'], p['product_type'])}", None, p["price"]
    if t == "PRODUCT_PRICE_CHANGED":
        return f"product:{p['product_id']}", p["from"], p["to"]
    if t == "PRODUCT_REMOVED":
        return f"product:{p['product_id']}", p["product_id"], None
    if t in ("PRICE_QUOTED", "PRICE_ACCEPTED"):
        return "vehicle_price", None, p["vehicle_price"]
    if t == "LENDER_DECISION":
        return "credit_decision", None, p["decision"]
    return None, None, None


def event_out(e: EventRow, deal_number: str, version_after: int) -> DealEventOut:
    field, old, new = change_of(e)
    t = e.event_type
    shown = (
        "CREDIT_APPROVED"
        if t == "LENDER_DECISION" and e.payload.get("decision") == "approved"
        else FRONTEND_EVENT_TYPE.get(t, t)
    )
    return DealEventOut(
        id=e.id, deal_id=deal_number, seq=e.seq, type=shown, event_type=t, field=field, old_value=old, new_value=new,
        actor_id=e.actor_id, reason=e.payload.get("reason_code"), timestamp=e.occurred_at, version_after=version_after,
        hash=e.hash, prev_hash=e.prev_hash, payload=e.payload,
    )  # fmt: skip
