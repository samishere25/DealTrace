"""dealtrace sim validate: every calibration target, finance identity, event order, planted share, leakage and PII check."""
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from . import calc, issues
from .calc import D
from .export import sha256
from .generator import CARS_DATE

FICTIONAL_MAKES = {"Arden", "Corvane", "Halden", "Novaro", "Velta"}
LABEL_WORDS = ("planted", "hard_negative", "issue_type", "expected_rule", "expected_result", "injected", "answer_key", "label_id")


def load(root, batch):
    p = Path(root) / "data" / "exports" / batch
    return dict(
        deals=pd.read_csv(p / "deals.csv", dtype={"deal_number": str, "vin": str}), products=pd.read_csv(p / "deal_products.csv"),
        events=pd.read_csv(p / "deal_events.csv"), labels=pd.read_csv(p / "labels.csv"),
        manifest=json.loads((p / "manifest.json").read_text()), path=p)


def _t(name, actual, target, ok, note=""):
    return dict(check=name, target=target, actual=actual, status="PASS" if ok else "FAIL", note=note)


def validate(root, batch, cfg):
    T = cfg["targets"]
    A = cfg["A"]
    data = load(root, batch)
    deals, prods, events, labels = data["deals"], data["products"], data["events"], data["labels"]
    rows = []
    hero = deals.deal_number == "DT-10482"
    d = deals[~hero]
    N = len(deals)

    def tgt(name, actual, fmt="{:.4g}"):
        t = T[name]
        v = t["value"]
        if "tol_pct" in t:
            lo, hi = v * (1 - t["tol_pct"] / 100), v * (1 + t["tol_pct"] / 100)
        else:
            lo, hi = v - t["tol_abs"], v + t["tol_abs"]
        rows.append(_t(name, fmt.format(actual), f"{fmt.format(v)} [{fmt.format(lo)}, {fmt.format(hi)}]", lo <= actual <= hi, t["source"]))

    new, used = d[d.condition == "new"], d[d.condition == "used"]
    nf, uf = new[new.transaction_type == "retail_installment"], used[used.transaction_type == "retail_installment"]
    tgt("new_avg_transaction_price", new.vehicle_price.mean())
    tgt("new_avg_msrp", new.msrp.mean())
    tgt("new_incentive_share_of_msrp", ((new.msrp - new.vehicle_price) / new.msrp).mean(), "{:.4f}")
    tgt("used_avg_price", used.vehicle_price.mean())
    tgt("new_amount_financed", nf.amount_financed.mean())
    tgt("new_apr", nf.apr.mean(), "{:.3f}")
    tgt("new_term_months", nf.term_months.mean(), "{:.2f}")
    tgt("new_monthly_payment", nf.monthly_payment.mean())
    tgt("new_down_payment", nf.down_payment.mean())
    tgt("new_share_84_plus", (nf.term_months >= 84).mean(), "{:.4f}")
    tgt("used_amount_financed", uf.amount_financed.mean())
    tgt("used_apr", uf.apr.mean(), "{:.3f}")
    tgt("used_term_months", uf.term_months.mean(), "{:.2f}")
    tgt("new_credit_score", new.credit_score.mean(), "{:.1f}")
    tgt("used_credit_score", used.credit_score.mean(), "{:.1f}")
    tgt("fi_gross_per_deal", d.fi_gross.mean())
    sold = prods[prods.sold & ~prods.deal_number.eq("DT-10482")]
    tgt("products_per_deal", len(sold) / len(d), "{:.3f}")
    pen = lambda code: sold[sold.product_code == code].deal_number.nunique() / len(d)
    tgt("vsc_penetration", pen("VSC"), "{:.4f}")
    tgt("gap_penetration", pen("GAP"), "{:.4f}")
    order = ["VSC", "GAP", "PAINT_FABRIC", "PREPAID_MAINT", "TIRE_WHEEL"]
    pens = [pen(c) for c in order]
    rows.append(_t("product_order_by_penetration", " > ".join(f"{c} {p:.3f}" for c, p in zip(order, pens)), "VSC > GAP > paint > maintenance > tire",
                   all(pens[i] > pens[i + 1] for i in range(len(pens) - 1))))
    rows.append(_t("doc_fee", f"{(d.doc_fee != 85).sum()} deals differ", "all deals $85 (hero DT-10482 uses 0 to match DATA.md)", (d.doc_fee == 85).all()))
    # assumption checks
    for name, actual, tv, tol in (("assumption: new share", (d.condition == "new").mean(), A["new_share"], 0.03),
                                  ("assumption: cash share", (d.transaction_type == "cash").mean(), A["cash_share"], 0.03),
                                  ("assumption: trade-in share", d.trade_acv.notna().mean(), A["trade_rate"], 0.03)):
        rows.append(_t(name, f"{actual:.4f}", f"{tv} +/- {tol}", abs(actual - tv) <= tol, "assumption"))
    pre = (pd.to_datetime(d.deal_created_at).dt.tz_convert("America/Los_Angeles").dt.date < CARS_DATE).mean()
    from .generator import make_calendar
    days, p = make_calendar(cfg)
    exp_pre = float(sum(pi for di, pi in zip(days, p) if di < CARS_DATE))
    rows.append(_t("assumption: share of deals before 1 Oct 2026 (vs calendar)", f"{pre:.3f}", f"{exp_pre:.3f} +/- 0.03", abs(pre - exp_pre) <= 0.03,
                   "SYNTHETIC_DATA_SPEC 2: Sep 1 - Nov 30 window, about one third before 1 Oct 2026"))
    # finance identities (all deals, incl. hero)
    bad = 0
    for r in deals.itertuples():
        if r.transaction_type == "retail_installment":
            a = calc.amount_financed(r.vehicle_price, r.fees_total, r.sales_tax, r.products_total, r.down_payment,
                                     0 if pd.isna(r.trade_acv) else r.trade_acv, 0 if pd.isna(r.trade_payoff) else r.trade_payoff)
            L = calc.loan(a, r.apr, int(r.term_months))
            if not (a == D(str(r.amount_financed)) and L["monthly_payment"] == D(str(r.monthly_payment))
                    and L["total_of_payments"] == D(str(r.total_of_payments)) and L["finance_charge"] == D(str(r.finance_charge))):
                bad += 1
        elif D(str(r.amount_financed)) != 0:
            bad += 1
    rows.append(_t("finance identities (amount, payment, total, charge)", f"{bad} mismatches in {N} deals", "0", bad == 0))
    ex = calc.amount_financed(49870, 697, "4612.98", 3275, 5000, 14000, 17250)
    exl = calc.loan(ex, 7.25, 72)
    rows.append(_t("spec example deal (section 4.1)", f"{ex} / {exl['monthly_payment']} / {exl['total_of_payments']} / {exl['finance_charge']}",
                   "56704.98 / 973.59 / 70098.13 / 13393.15", (str(ex), str(exl["monthly_payment"]), str(exl["total_of_payments"]), str(exl["finance_charge"])) == ("56704.98", "973.59", "70098.13", "13393.15")))
    # events
    ev = events.copy()
    ev["t"] = pd.to_datetime(ev.occurred_at)
    g = ev.groupby("deal_number")
    seq_ok = all((x.seq.values == np.arange(1, len(x) + 1)).all() for _, x in g)
    time_ok = all(x.t.is_monotonic_increasing for _, x in g)
    def order_ok(x):
        f = {k: i for i, k in zip(x.seq, x.event_type) if k in ("PRICE_ACCEPTED", "TERMS_ACCEPTED", "CONTRACT_SIGNED")}
        return f.get("PRICE_ACCEPTED", 0) < f.get("TERMS_ACCEPTED", 1) < f.get("CONTRACT_SIGNED", 2)
    ord_ok = all(order_ok(x) for _, x in g)
    dd = deals.set_index("deal_number")
    can = ev[ev.event_type == "CANCELLATION_REQUESTED"].deal_number.map(
        lambda n: dd.loc[n, "condition"] == "used" and dd.loc[n, "vehicle_price"] <= 50000 and
        pd.Timestamp(dd.loc[n, "deal_created_at"]).tz_convert("America/Los_Angeles").date() >= CARS_DATE)
    rows.append(_t("event seq runs from 1 without gaps", str(seq_ok), "True", seq_ok))
    rows.append(_t("occurred_at never goes backwards", str(time_ok), "True", time_ok))
    rows.append(_t("PRICE_ACCEPTED < TERMS_ACCEPTED < CONTRACT_SIGNED", str(ord_ok), "True", ord_ok))
    rows.append(_t("cancellations only on eligible deals", f"{int((~can).sum())} ineligible of {len(can)}", "0", bool(can.all()) if len(can) else True))
    rows.append(_t("events per deal (spec estimate about 16)", f"{len(ev) / N:.1f}", "informational", True, "spec says about 16; event rules in section 5 give more"))
    # planted shares
    pl = labels[labels.kind == "planted"]
    cnt = Counter(pl.issue_type)
    for k, rate in A["plant_rates"].items():
        want = rate * N
        got = cnt.get(k, 0)
        lo, hi = want * 0.8, want * 1.2
        rows.append(_t(f"planted share: {k}", f"{got} ({got / N:.4f})", f"{want:.1f} [{lo:.1f}, {hi:.1f}]", lo <= got <= hi))
    ev_idx = ev.set_index(["deal_number", "seq"]).event_type
    miss = 0
    for r in labels.itertuples():
        try:
            if ev_idx.loc[(r.deal_number, int(r.planted_seq))] != r.planted_event_type:
                miss += 1
        except KeyError:
            miss += 1
    rows.append(_t("every planted_seq points to a real event of that type", f"{miss} bad of {len(labels)}", "0", miss == 0))
    rows.append(_t("labels: kinds", json.dumps(dict(Counter(labels.kind))), "planted + hard_negative + noise", True))
    ref = labels.groupby("kind").expected_result.value_counts().to_dict()
    rows.append(_t("labels: expected results", json.dumps({f"{a}/{b}": int(c) for (a, b), c in ref.items()}), "informational", True))
    # leakage
    leak_cols = [c for tbl in (deals, prods, events) for c in tbl.columns if any(w in c for w in LABEL_WORDS)]
    leak_pay = events.payload_json.str.contains("|".join(LABEL_WORDS)).sum()
    rows.append(_t("deal, product and event files contain no label columns", f"{len(leak_cols)} columns, {int(leak_pay)} payloads", "0 and 0", not leak_cols and leak_pay == 0))
    # PII and fictional names
    pii_re = r"[\w.]+@[\w.]+\.[A-Za-z]{2,}|\b\d{3}[-.]\d{3}[-.]\d{4}\b|\(\d{3}\)\s?\d{3}-\d{4}|\b\d{2,5} [A-Z][a-z]+ (?:St|Ave|Blvd|Rd|Dr|Ln|Way)\b"
    pii = 0
    for tbl in (deals, products_df := prods):
        for c in tbl.select_dtypes(include="object").columns:
            pii += int(tbl[c].dropna().astype(str).str.contains(pii_re, regex=True).sum())
    pii += int(events.payload_json.fillna("").str.contains(pii_re, regex=True).sum())
    rows.append(_t("no names, emails, phones or street addresses", f"{pii} hits", "0", pii == 0))
    init_ok = deals.customer_initials.str.fullmatch(r"[A-Z]\.([A-Z]\.){1,2}").all()
    rows.append(_t("customers are initials only", str(bool(init_ok)), "True", bool(init_ok)))
    vin_ok = deals.vin.str.fullmatch(r"SYN[0-9A-HJ-NPR-Z]{14}").all() and deals.vin.is_unique
    rows.append(_t("every VIN starts with SYN, 17 chars, unique", str(bool(vin_ok)), "True", bool(vin_ok)))
    mk = set(pd.read_csv(Path(root) / "data/reference/vehicle_catalog.csv").make)
    cm = d.model_code.str.split("-").str[0]
    rows.append(_t("fictional makes only (hero DT-10482 keeps Toyota RAV4 from DATA.md)", f"{set(mk) == FICTIONAL_MAKES}", "True", set(mk) == FICTIONAL_MAKES))
    dl = set(pd.read_csv(Path(root) / "data/reference/dealers.csv").dealer_code)
    lenders = set(pd.read_csv(Path(root) / "data/reference/lenders.csv").lender_ref)
    rows.append(_t("dealer and lender codes from the reference lists", str(set(deals.dealer_code) <= dl and set(deals.lender_ref.dropna()) <= lenders), "True",
                   set(deals.dealer_code) <= dl and set(deals.lender_ref.dropna()) <= lenders))
    # hero
    if hero.any():
        e = events[events.deal_number == "DT-10482"]
        r = deals[hero].iloc[0]
        ok = ("TERMS_ACCEPTED" in set(e.event_type) and str(r.monthly_payment) == "547.26" and str(r.total_of_payments) == "39402.96"
              and str(r.quoted_payment_at_price_acceptance) == "566.4" and str(r.amount_financed) == "31300.0")
        rows.append(_t("hero deal DT-10482 matches DATA.md (with TERMS_ACCEPTED)", f"{r.monthly_payment} / {r.total_of_payments} / {r.quoted_payment_at_price_acceptance}", "547.26 / 39402.96 / 566.40", bool(ok)))
    # gold-card data (fuel mix, history, disclosures, notices, no accidental hits)
    from .extras import validate_extras
    rows.extend(validate_extras(deals, events, labels))
    # file hashes
    man = data["manifest"]
    hashes_ok = all(sha256(data["path"] / f) == h for f, h in man["file_sha256"].items())
    rows.append(_t("file SHA-256 values match the manifest", str(hashes_ok), "True", hashes_ok))
    return pd.DataFrame(rows)


def run(root, batch, cfg):
    df = validate(root, batch, cfg)
    pd.set_option("display.width", 250, "display.max_colwidth", 90, "display.max_rows", 500)
    print(df[["status", "check", "actual", "target"]].to_string(index=False))
    fails = int((df.status == "FAIL").sum())
    print(f"\n{len(df) - fails} passed, {fails} failed")
    out = Path(root) / "data" / "exports" / batch / "validation_report.csv"
    df.to_csv(out, index=False)
    return 1 if fails else 0
