"""Deterministic deal builder for rule tests (rule_tests.deal_fixture).

A fixture spec describes one deal in a few keys; build() turns it into a full, catalog-valid event list on a
fixed timeline (one event every two minutes from 2026-10-20 09:50 Pacific). Every event goes through the catalog,
so a fixture can never hold a payload the real ingestion would refuse.

Spec keys (all optional):
  hero: true                 the hero deal DT-10482, as stored in data/scenarios/dt_10482.yaml
  financed: true|false       a retail installment deal (default) or a cash deal
  vehicle: {...}             overrides of the vehicle (condition, fuel_type, has_catalytic_converter, history,
                             gvwr_lbs, book_value (null allowed), odometer, manufacturer_warranty)
  vehicle_price, apr, term_months, down_payment, fees: [{code, amount}]
  ltv: "0.70"                set the down payment so amount financed / book value is this ratio
  menu: {compares_lower_payment} | null   a product menu (default: presented when there are products)
  products: [{type, price, term_months, term_miles, coverage, consent: e_signature|wet_signature|verbal_only|null,
              stage: before_terms|after_terms}]
  disclosures: [{type, stage: before_signing|after_signing, acknowledged}]  default: total_price, addon_not_required
                             and total_of_payments (financed only) before signing
  documents: [{doc_type, stage}]  default: buyers_order plus the contract; used vehicles also get the 3-day notice
  events: [{type, payload, stage: before_terms|after_products|after_terms|after_signing}]  anything else, e.g. RATE_CHANGED
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.events import catalog
from app.events.projector import ProjectorEvent, replay

START = datetime(2026, 10, 20, 16, 50, tzinfo=UTC)
STEP = timedelta(minutes=2)
BASE_VEHICLE: dict[str, Any] = {
    "vin": "SYNFX00000TEST001", "year": 2026, "make": "Toyota", "model": "RAV4", "trim": "XLE", "condition": "new",
    "odometer": 12, "gvwr_lbs": 4400, "msrp": "31900.00", "book_value": "30000.00",
    "manufacturer_warranty": {"months": 36, "miles": 36000, "in_service_date": "2026-10-20"},
    "fuel_type": "gas", "has_catalytic_converter": True, "history": None,
}  # fmt: skip
USED_DEFAULTS: dict[str, Any] = {
    "year": 2022, "odometer": 41000, "manufacturer_warranty": {"months": 36, "miles": 36000, "in_service_date": "2022-03-01"},
    "history": {"prior_crash": False, "prior_flood": False, "prior_mechanical_issue": False},
}  # fmt: skip
DEFAULT_DISCLOSURES = ("total_price", "addon_not_required", "total_of_payments")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _vehicle(spec: dict[str, Any]) -> dict[str, Any]:
    v = dict(BASE_VEHICLE)
    over = spec.get("vehicle") or {}
    if over.get("condition") == "used":
        v.update(USED_DEFAULTS)
    v.update(over)
    return v


def _product(i: int, p: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "product_id": f"P-FX{i:04d}", "product_type": p["type"], "provider": p.get("provider", "DriveCare"),
        "price": p.get("price", "1000.00"), "dealer_cost": None, "term_months": p.get("term_months", 60),
        "term_miles": p.get("term_miles"), "coverage": p.get("coverage"), "consent": None,
    }  # fmt: skip
    return body


def build(spec: dict[str, Any]) -> list[ProjectorEvent]:
    if spec.get("hero"):
        from app.dms_sim import scenarios

        sc = scenarios.load("dt_10482", dealer_id="0193a000-0000-7000-8000-0000000000d1")
        return [ProjectorEvent(i, e.event_type, catalog.normalise(e.event_type, e.payload), e.occurred_at, f"fx-{i}")
                for i, e in enumerate(sc.events, start=1)]  # fmt: skip

    financed = spec.get("financed", True)
    vehicle = _vehicle(spec)
    price = Decimal(str(spec.get("vehicle_price", vehicle.get("book_value") or "30000.00")))
    fees = spec.get("fees", [])
    fees_total = sum((Decimal(str(f["amount"])) for f in fees), Decimal("0"))
    products = spec.get("products", [])
    apr, term = str(spec.get("apr", "6.900")), int(spec.get("term_months", 60))
    down = Decimal(str(spec.get("down_payment", "3000.00")))
    if "ltv" in spec:
        book = Decimal(str(vehicle["book_value"]))
        before_terms = sum((Decimal(str(p.get("price", "1000.00"))) for p in products), Decimal("0"))
        down = (price + fees_total + before_terms - Decimal(str(spec["ltv"])) * book).quantize(
            Decimal("0.01")
        )

    raw: list[tuple[str, dict[str, Any]]] = []

    def add(t: str, payload: dict[str, Any]) -> None:
        raw.append((t, payload))

    def extra(stage: str) -> None:
        for e in spec.get("events", []):
            if e.get("stage", "before_terms") == stage:
                add(e["type"], dict(e["payload"]))

    total = str((price + fees_total).quantize(Decimal("0.01")))
    add("DEAL_CREATED", {"dealer_id": "0193a000-0000-7000-8000-0000000000d1", "deal_number": "DT-90001",
                         "channel": "showroom", "salesperson_ref": "SP-05"})  # fmt: skip
    add("CUSTOMER_ATTACHED", {"customer_initials": "FX", "state_code": "CA"})
    add("VEHICLE_SELECTED", vehicle)
    add("PRICE_QUOTED", {"vehicle_price": str(price), "fees": fees, "total_price": total})
    add("PRICE_ACCEPTED", {"vehicle_price": str(price), "fees": fees, "total_price": total,
                           "acceptance_method": "signed_worksheet"})  # fmt: skip
    if financed:
        add(
            "FINANCE_TERMS_PROPOSED",
            {"apr": apr, "term_months": term, "down_payment": str(down), "lender_ref": "PCCU"},
        )
        add("CREDIT_APP_SUBMITTED", {"lender_refs": ["PCCU"]})
        add("LENDER_DECISION", {"lender_ref": "PCCU", "decision": "approved", "buy_rate": apr, "max_amount": None,
                                "max_term": None, "conditions": []})  # fmt: skip
    extra("before_terms")
    menu = spec.get("menu", {"compares_lower_payment": False} if products else None)
    if menu is not None:
        options = [{"product_type": p["type"], "price": p.get("price", "1000.00"), "term_months": p.get("term_months", 60)}
                   for p in products] or [{"product_type": "VSC", "price": "1500.00", "term_months": 60}]  # fmt: skip
        add("PRODUCT_MENU_PRESENTED", {"options": options, "payment_options": [],
                                       "compares_lower_payment": bool(menu.get("compares_lower_payment", False))})  # fmt: skip
    bodies = [(_product(i, p), p) for i, p in enumerate(products, start=1)]
    for body, p in bodies:
        if p.get("stage", "before_terms") == "before_terms":
            add("PRODUCT_ADDED", body)
            _consent(raw, p)
    extra("after_products")
    disclosures = spec.get("disclosures")
    if disclosures is None:
        disclosures = [{"type": d} for d in DEFAULT_DISCLOSURES if financed or d != "total_of_payments"]
    for d in disclosures:
        if d.get("stage", "before_signing") == "before_signing":
            add(
                "DISCLOSURE_PRESENTED",
                {"disclosure_type": d["type"], "version": "v1", "acknowledged": d.get("acknowledged", True)},
            )
    terms_ids = [b["product_id"] for b, p in bodies if p.get("stage", "before_terms") == "before_terms"]
    add("TERMS_ACCEPTED", {"total_price": total, "product_ids": terms_ids, "apr": apr if financed else None,
                           "term_months": term if financed else None, "monthly_payment": None,
                           "acceptance_method": "e_signature"})  # fmt: skip
    for body, p in bodies:
        if p.get("stage") == "after_terms":
            add("PRODUCT_ADDED", body)
            _consent(raw, p)
    extra("after_terms")
    documents = spec.get("documents")
    if documents is None:
        documents = [{"doc_type": "buyers_order"},
                     {"doc_type": "retail_installment_contract" if financed else "cash_bill_of_sale"}]  # fmt: skip
        if vehicle.get("condition") == "used":
            documents.insert(0, {"doc_type": "three_day_cancel_notice"})
    for d in documents:
        if d.get("stage", "before_signing") == "before_signing":
            add(
                "DOCUMENT_ATTACHED",
                {"doc_type": d["doc_type"], "signed": True, "doc_sha256": _sha(d["doc_type"])},
            )

    events = _stamp(raw)
    state = replay(events)[-1]
    final = None
    if financed:
        fin, comp = state.state["finance"], state.computed
        final = {"apr": fin["apr"], "term_months": fin["term_months"], "amount_financed": comp["amount_financed"],
                 "monthly_payment": comp["monthly_payment"], "products": list(state.state["products"])}  # fmt: skip
    raw.append(("CONTRACT_SIGNED", {"contract_date": date(2026, 10, 20).isoformat(), "final_terms": final}))
    for d in disclosures:
        if d.get("stage") == "after_signing":
            raw.append(("DISCLOSURE_PRESENTED", {"disclosure_type": d["type"], "version": "v1",
                                                 "acknowledged": d.get("acknowledged", True)}))  # fmt: skip
    for d in documents:
        if d.get("stage") == "after_signing":
            raw.append(
                (
                    "DOCUMENT_ATTACHED",
                    {"doc_type": d["doc_type"], "signed": True, "doc_sha256": _sha(d["doc_type"])},
                )
            )
    extra_after = [
        (e["type"], dict(e["payload"])) for e in spec.get("events", []) if e.get("stage") == "after_signing"
    ]
    return _stamp(raw + extra_after)


def _consent(raw: list[tuple[str, dict[str, Any]]], p: dict[str, Any]) -> None:
    method = p.get("consent", "e_signature")
    if method:
        raw[-1][1]["consent"] = {"method": method, "captured_at": "2026-10-20T17:00:00Z"}


def _stamp(raw: list[tuple[str, dict[str, Any]]]) -> list[ProjectorEvent]:
    out = []
    for i, (t, p) in enumerate(raw, start=1):
        at = START + STEP * (i - 1)
        if t == "PRODUCT_ADDED" and p.get("consent"):
            p = {**p, "consent": {**p["consent"], "captured_at": at.isoformat().replace("+00:00", "Z")}}
        out.append(ProjectorEvent(i, t, catalog.normalise(t, p), at, f"fx-{i}"))
    return out
