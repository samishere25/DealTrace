"""Batch builder: plans -> constructs -> events/deals/products/labels. Includes the hero deal DT-10482."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from . import calc, issues
from .calc import D, money
from . import generator as g
from .generator import PT, UTC, iso, jp

DEAL_COLS = ["batch_id", "deal_number", "dealer_code", "channel", "salesperson_ref", "fi_manager_ref", "deal_created_at",
             "customer_initials", "customer_state", "credit_score", "credit_tier", "condition", "model_code", "model_year", "vin",
             "odometer", "msrp", "book_value", "gvwr_lbs", "warranty_basic_remaining_months", "warranty_basic_remaining_miles",
             "transaction_type", "vehicle_price", "doc_fee", "dmv_fees", "fees_total", "sales_tax", "trade_acv", "trade_payoff",
             "down_payment", "products_total", "amount_financed", "lender_ref", "buy_rate", "dealer_markup_pts", "apr", "term_months",
             "monthly_payment", "total_of_payments", "finance_charge", "ltv", "price_accepted_at", "terms_accepted_at",
             "contract_signed_at", "quoted_payment_at_price_acceptance", "fi_gross", "status", "event_count"]
PRODUCT_COLS = ["deal_number", "product_id", "product_code", "product_type", "provider", "offered", "sold", "price", "dealer_cost",
                "term_months", "term_miles", "added_at", "added_seq", "added_after_terms_accepted", "consent_method",
                "consent_captured_at", "removed_at", "vsc_overlap_months", "gap_max_expected_payout"]
EVENT_COLS = ["deal_number", "seq", "event_type", "occurred_at", "actor_type", "actor_id", "source", "idempotency_key", "payload_json"]
LABEL_COLS = ["label_id", "batch_id", "deal_number", "issue_type", "kind", "variant", "expected_rule_key", "expected_result",
              "planted_seq", "planted_event_type", "expected_severity", "exposure_usd", "fi_manager_ref", "details"]
MONEY = {"deals": ["msrp", "book_value", "vehicle_price", "doc_fee", "dmv_fees", "fees_total", "sales_tax", "trade_acv", "trade_payoff",
                   "down_payment", "products_total", "amount_financed", "monthly_payment", "total_of_payments", "finance_charge",
                   "quoted_payment_at_price_acceptance", "fi_gross"],
         "products": ["price", "dealer_cost", "gap_max_expected_payout"], "labels": ["exposure_usd"]}


def hero(cfg, batch_id, seed):
    """DT-10482 exactly as in frontend docs/DATA.md, plus a TERMS_ACCEPTED event. Zero fees and tax (as in DATA.md)."""
    dn = "DT-10482"
    def L(h, m, s=0):
        return datetime(2026, 10, 20, h, m, s, tzinfo=PT).astimezone(UTC)
    price, down = D(34000), D(6000)
    fm, sp = "FM-02", "SP-05"
    a0 = money(price - down)
    l60 = calc.loan(a0, 7.9, 60)
    gap, vsc = D(900), D(2400)
    A1 = money(price - down + gap + vsc)
    l72 = calc.loan(A1, 7.9, 72)
    l60b = calc.loan(A1, 7.9, 60)
    # Events come from data/scenarios/dt_10482.yaml (spec catalog shapes); the seed swaps dealer_id for the real id.
    from .scenarios import load
    sc = load("dt_10482", dealer_id=cfg.get("dealer_ids", {}).get("HM-SJ"))
    ev = [dict(deal_number=dn, seq=e.seq, event_type=e.event_type, occurred_at=e.occurred_at, actor_type="dms",
               actor_id=e.actor_id, source=sc.source, idempotency_key=e.idempotency_key, payload=e.payload) for e in sc.events]
    seq_of = {(e["event_type"], e["payload"].get("product_id")): e["seq"] for e in ev}
    s_gap = seq_of[("PRODUCT_ADDED", "P-900001")]
    s_vsc = seq_of[("PRODUCT_ADDED", "P-900002")]
    s_term = seq_of[("TERM_CHANGED", None)]
    n = len(ev)
    reserve = D(0)
    gc, vc = money(gap * D("0.33")), money(vsc * D("0.55"))
    gross = (gap - gc) + (vsc - vc)
    deal = dict(batch_id=batch_id, deal_number=dn, dealer_code="HM-SJ", channel="showroom", salesperson_ref=sp, fi_manager_ref=fm,
        deal_created_at=iso(L(9, 31, 12)), customer_initials="M.A.", customer_state="CA", credit_score=742, credit_tier="prime", condition="new",
        model_code="TY-RAV4-XLE", model_year=2026, vin="SYNHR2KLMA0010482", odometer=12, msrp=D(35900), book_value=D(34000), gvwr_lbs=4400,
        warranty_basic_remaining_months=36, warranty_basic_remaining_miles=35988, transaction_type="retail_installment", vehicle_price=price,
        doc_fee=D(0), dmv_fees=D(0), fees_total=D(0), sales_tax=D(0), trade_acv=None, trade_payoff=None, down_payment=down, products_total=gap + vsc,
        amount_financed=A1, lender_ref="PCCU", buy_rate=7.9, dealer_markup_pts=0.0, apr=7.9, term_months=72, ltv=(A1 / D(34000)).quantize(D("0.0001")),
        price_accepted_at=iso(L(10, 5)), terms_accepted_at=iso(L(10, 30)), contract_signed_at=iso(L(11, 10)),
        quoted_payment_at_price_acceptance=l60["monthly_payment"], fi_gross=money(gross), status="contracted", event_count=n, **l72)
    terms_at = L(10, 30)
    def prow(pid_, code, ptype, prov, p, cost, term, miles, seq, tt, overlap, payout):
        return dict(deal_number=dn, product_id=pid_, product_code=code, product_type=ptype, provider=prov, offered=True, sold=True, price=p,
                    dealer_cost=cost, term_months=term, term_miles=miles, added_at=iso(tt), added_seq=seq, added_after_terms_accepted=True,
                    consent_method="e_signature", consent_captured_at=iso(tt), removed_at=None, vsc_overlap_months=overlap, gap_max_expected_payout=payout)
    payout = calc.gap_max_payout(A1, 7.9, 72, D(34000), 0.23, 0.125, 1.5)  # hero uses compact-SUV-like depreciation so GAP shows a real benefit
    prods = [prow("P-900001", "GAP", "guaranteed_asset_protection", "ShieldPoint", gap, gc, 72, None, s_gap, L(10, 40), None, payout),
             prow("P-900002", "VSC", "vehicle_service_contract", "DriveCare", vsc, vc, 72, 75000, s_vsc, L(10, 40, 50), 36, None)]
    for k, (code, ptype, prov, p, term, miles) in enumerate([("PAINT_FABRIC", "paint_and_fabric_protection", "ClearGuard", 799, 60, None),
            ("PREPAID_MAINT", "prepaid_maintenance", "Mainline Care", 949, 36, 36000), ("TIRE_WHEEL", "tire_and_wheel", "TreadSafe", 849, 60, None),
            ("THEFT_ETCH", "theft_deterrent", "TraceLock", 349, 60, None)], 3):
        prods.append(dict(deal_number=dn, product_id=f"P-90000{k}", product_code=code, product_type=ptype, provider=prov, offered=True, sold=False,
                          price=D(p), dealer_cost=money(D(p) * D("0.4")), term_months=term, term_miles=miles, added_at=None, added_seq=None,
                          added_after_terms_accepted=False, consent_method=None, consent_captured_at=None, removed_at=None, vsc_overlap_months=None,
                          gap_max_expected_payout=None))
    ext = max(D(0), l72["total_of_payments"] - l60b["total_of_payments"])
    labs = [dict(key="late_add_on", variant="after_terms", marker=(s_gap, "PRODUCT_ADDED"), exposure=gap + vsc, code="GAP"),
            dict(key="payment_masking", variant="clear", marker=(s_term, "TERM_CHANGED"), exposure=ext,
                 rise=float(l72["monthly_payment"] / l60["monthly_payment"] - 1), total_rise=float(l72["total_of_payments"] - l60["total_of_payments"])),
            dict(key="warranty_overlap", variant="overlap_24_36", marker=(s_vsc, "PRODUCT_ADDED"), exposure=money(vsc * D(36) / D(72)), overlap=36)]
    for c in labs:
        c["kind"] = "planted"
    return deal, prods, ev, labs


def calibrate(cfg, seed, n_gen, deal_start, cal):
    """Two-pass calibration: rescale prices and financed down payments so batch means hit the aim_* values (same RNG streams)."""
    A = dict(cfg["A"])
    for _ in range(2):
        cfg2 = {**cfg, "A": A}
        pl = [g.build_plan(i, seed, cfg2, cal, deal_start) for i in range(n_gen)]
        npx = [float(p["price"]) for p in pl if p["condition"] == "new"]
        upx = [float(p["price"]) for p in pl if p["condition"] == "used"]
        nd = [float(p["down"]) for p in pl if p["condition"] == "new" and p["financed"]]
        ud = [float(p["down"]) for p in pl if p["condition"] == "used" and p["financed"]]
        A["new_price_scale"] *= A["aim_new_price"] / (sum(npx) / len(npx))
        A["used_price_scale"] *= A["aim_used_price"] / (sum(upx) / len(upx))
        A["down_scale_new"] *= A["aim_down_new"] / (sum(nd) / len(nd))
        A["down_scale_used"] *= A["aim_down_used"] / (sum(ud) / len(ud))
    return {**cfg, "A": A}


def build(cfg, batch_id, seed, n, deal_start, with_hero):
    cal = g.make_calendar(cfg)
    n_gen = n - (1 if with_hero else 0)
    cfg = calibrate(cfg, seed, n_gen, deal_start, cal)
    A = cfg["A"]
    plans = [g.build_plan(i, seed, cfg, cal, deal_start) for i in range(n_gen)]
    from .extras import assign_extras, enrich
    for pl in plans:
        enrich(pl, seed)  # gold-card attributes from their own random stream
    issues.assign(plans, seed, cfg, hero_keys=(("late_add_on", "payment_masking", "warranty_overlap") if with_hero else ()))
    deals, prods, events, labels = [], [], [], []
    for pl in plans:
        for c in pl["constructs"]:
            g.apply_construct(pl, c, cfg, seed)
    # After apply_construct, so the pools see each product's final state (sold, removed, added late).
    cfg["extra_counts"] = assign_extras(plans, seed, cfg)
    for pl in plans:
        deal, pr, ev, _ = g.render(pl, cfg, seed, batch_id)
        deals.append(deal); prods += pr; events += ev
    labels = issues.label_rows(plans, batch_id)
    if with_hero:
        d, pr, ev, labs = hero(cfg, batch_id, seed)
        deals.insert(0, d); prods = pr + prods; events = ev + events
        for c in labs:
            labels.insert(0, dict(
                label_id=str(__import__("uuid").uuid5(__import__("uuid").NAMESPACE_URL, f"dealtrace/{batch_id}/DT-10482/{c['key']}/planted")),
                batch_id=batch_id, deal_number="DT-10482", issue_type=c["key"], kind="planted", variant=c["variant"],
                expected_rule_key=issues.RULE[c["key"]], expected_result="fire", planted_seq=c["marker"][0], planted_event_type=c["marker"][1],
                expected_severity=issues.SEVERITY[c["key"]], exposure_usd=c["exposure"], fi_manager_ref="FM-02",
                details={k: v for k, v in c.items() if k in ("rise", "total_rise", "overlap", "code")}))
        hero_rows = [r for r in labels if r["deal_number"] == "DT-10482"]
        labels[len(hero_rows):len(hero_rows)] = issues.secondary_rows(hero_rows)
    ev_rows = [dict(deal_number=e["deal_number"], seq=e["seq"], event_type=e["event_type"], occurred_at=iso(e["occurred_at"]),
                    actor_type=e["actor_type"], actor_id=e["actor_id"], source=e["source"], idempotency_key=e["idempotency_key"],
                    payload_json=json.dumps(e["payload"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)) for e in events]
    lab_rows = []
    for r in labels:
        r = dict(r)
        r["details"] = json.dumps(r["details"], sort_keys=True, separators=(",", ":"))
        lab_rows.append(r)
    return dict(deals=pd.DataFrame(deals, columns=DEAL_COLS), products=pd.DataFrame(prods, columns=PRODUCT_COLS),
                events=pd.DataFrame(ev_rows, columns=EVENT_COLS), labels=pd.DataFrame(lab_rows, columns=LABEL_COLS))
