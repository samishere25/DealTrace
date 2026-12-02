"""Answer key: which deals get planted issues, hard negatives and noise, and the label rows that describe them.
Labels are produced here only; nothing in the deal, product or event files refers to them."""
import uuid
from datetime import date
from decimal import Decimal

import numpy as np

from .generator import CARS_DATE, rs
from .calc import D

# Expected rule per issue. Law lane: CA.CARS.* gold cards. Policy lane (no confirmed CARS Act section):
# DT.POLICY.* checks under docs/policies/DEALTRACE_POLICY_v1.md. payment_masking expects the CARS card
# CA.CARS.LOWER_PAYMENT_WARNING (user decision: "Both"; DT.POLICY.PAYMENT_MASKING fires too).
RULE = {
    "late_add_on": "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED",
    "fee_after_acceptance": "DT.POLICY.FEE_AFTER_PRICE_ACCEPTED",
    "payment_masking": "CA.CARS.LOWER_PAYMENT_WARNING",
    "rate_after_approval": "DT.POLICY.RATE_UP_AFTER_APPROVAL",
    "missing_reason": "DT.POLICY.RATE_CHANGE_NO_REASON",
    "duplicate_coverage": "DT.POLICY.DUPLICATE_COVERAGE",
    "warranty_overlap": "DT.POLICY.VSC_WARRANTY_OVERLAP",
    "gap_no_benefit": "DT.POLICY.GAP_NO_POSSIBLE_PAYOUT",  # policy lane (team decision 2026-12-02)
    "missing_disclosure": "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE",  # by variant, see DISCLOSURE_RULE
    "price_outlier": None,
    "ev_oil_change": "CA.CARS.EV_OIL_CHANGE",
    "cat_marking_no_converter": "CA.CARS.CAT_MARKING_NO_CONVERTER",
    "nitrogen_low_purity": "CA.CARS.NITROGEN_LOW_PURITY",
    "paint_voids_warranty": "CA.CARS.PAINT_PROTECTION_VOIDS_WARRANTY",
    "vsc_void_preexisting": "CA.CARS.VSC_VOID_PREEXISTING",
    "cancel_notice_missing": "CA.CARS.THREE_DAY_CANCEL_NOTICE",
}
DISCLOSURE_RULE = {
    "addon_not_required": "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE",
    "total_of_payments": "CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE",
    "lower_payment_warning": "CA.CARS.LOWER_PAYMENT_WARNING",
    "lower_payment_compared_with_warning": "CA.CARS.LOWER_PAYMENT_WARNING",
}
SEVERITY = {
    "late_add_on": "high", "fee_after_acceptance": "high", "payment_masking": "medium", "rate_after_approval": "high",
    "missing_reason": "low", "duplicate_coverage": "medium", "warranty_overlap": "medium", "gap_no_benefit": "medium",
    "missing_disclosure": "medium", "price_outlier": "info", "ev_oil_change": "high", "cat_marking_no_converter": "high",
    "nitrogen_low_purity": "high", "paint_voids_warranty": "high", "vsc_void_preexisting": "high",
    "cancel_notice_missing": "high",
}
GROUP_A = {"late_add_on", "payment_masking", "duplicate_coverage", "gap_no_benefit", "price_outlier", "warranty_overlap"}
GROUP_B = {"fee_after_acceptance", "rate_after_approval", "missing_reason", "missing_disclosure"}
# Issues judged by the CARS Act (operative 2026-10-01): earlier deals are labelled not_in_effect. Policy checks
# apply to every deal (the internal policy was adopted 2026-01-01).
CARS_TYPES = {"payment_masking", "missing_disclosure", "ev_oil_change", "cat_marking_no_converter",
              "nitrogen_low_purity", "paint_voids_warranty", "vsc_void_preexisting", "cancel_notice_missing"}
VARIANTS = {
    "late_add_on": [("after_terms", 0.6), ("no_consent", 0.4)],
    "fee_after_acceptance": [("one_fee", 0.5), ("two_fees", 0.5)],
    "payment_masking": [("clear", 0.7), ("near_threshold", 0.3)],
    "rate_after_approval": [("small", 0.5), ("large", 0.5)],
    "missing_reason": [("increase", 0.5), ("decrease", 0.5)],
    "duplicate_coverage": [("same_provider", 0.5), ("different_provider", 0.5)],
    "warranty_overlap": [("overlap_24_36", 1.0)],
    "gap_no_benefit": [("ltv_0.60_0.80", 1.0)],
    "missing_disclosure": [("addon_not_required", 0.4), ("total_of_payments", 0.3), ("lower_payment_warning", 0.3)],
    "price_outlier": [("outlier", 1.0)],
}
HN_KEYS = ["hn_added_removed", "hn_apr_lowered", "hn_customer_restructure", "hn_gap_high_ltv", "hn_vsc_expired",
           "hn_dmv_fee_lowered", "hn_heavy_duty"]
HN_META = {  # key -> (issue_type being tested, variant)
    "hn_added_removed": ("late_add_on", "added_then_removed"),
    "hn_apr_lowered": ("rate_after_approval", "apr_lowered_better_rate"),
    "hn_customer_restructure": ("payment_masking", "customer_restructure_with_reason"),
    "hn_gap_high_ltv": ("gap_no_benefit", "gap_with_ltv_1.15_plus"),
    "hn_vsc_expired": ("warranty_overlap", "used_vsc_warranty_expired"),
    "hn_dmv_fee_lowered": ("fee_after_acceptance", "dmv_fee_correction_lower"),
}


def features(pl, cfg=None, seed=0):
    from .generator import in_contract
    cont = {p["code"] for p in in_contract(pl)}
    book = pl["book"]
    ltv = None
    if pl["financed"] and book:
        from .generator import dm_math
        ltv = float(dm_math(pl)["A"] / book)
    gapdue = None
    if pl["financed"] and book:
        from .generator import dm_math
        gapdue = float(dm_math(pl, gap_in=True)["total_due"] / book)
    mask_ok = False
    if pl["financed"] and cfg is not None:
        from .generator import mask_search
        cats = {r["product_code"]: r for r in cfg["products"].to_dict("records")}
        sol = mask_search(pl, cats, rs(seed, pl["idx"], 77), "relaxed", 200)
        pl["_mask_relaxed"] = sol
        mask_ok = sol is not None
    return dict(mask_ok=mask_ok, gapdue=gapdue, financed=pl["financed"], new=pl["condition"] == "new", wr=pl["wr_months"], cont=cont, book=book is not None,
                ltv=ltv, markup=pl["markup"] or 0, post_oct=pl["deal_date"] >= CARS_DATE, hd=pl["segment"] == "hd_pickup",
                used=pl["condition"] == "used", price=float(pl["price"]), unsold_va=[k for k in ("VSC", "PAINT_FABRIC") if k in pl["prods"] and not pl["prods"][k]["sold"]],
                fm_boost=(pl["dealer_code"], pl["fm_ref"]) in {("HM-SJ", "FM-02"), ("HM-FR", "FM-01")})


def eligible(key, f):
    if key == "late_add_on": return bool(f["unsold_va"])
    if key == "payment_masking": return f["financed"] and f["mask_ok"]
    if key in ("rate_after_approval", "missing_reason"): return f["financed"]
    if key == "warranty_overlap": return f["new"] or f["wr"] >= 24
    if key == "gap_no_benefit": return f["financed"] and f["book"] and f["gapdue"] is not None and 0.72 <= f["gapdue"] <= 1.6
    if key == "hn_apr_lowered": return f["financed"] and f["markup"] >= 0.25
    if key == "hn_customer_restructure": return f["financed"]
    if key == "hn_gap_high_ltv": return f["financed"] and "GAP" in f["cont"] and f["ltv"] is not None and f["ltv"] >= 1.15
    if key == "hn_vsc_expired": return f["used"] and "VSC" in f["cont"] and f["wr"] == 0
    if key == "noise_no_book": return f["financed"] and "GAP" in f["cont"] and f["book"]
    if key == "noise_data_entry": return f["financed"]
    if key == "hn_heavy_duty": return f["hd"] and f["post_oct"]
    return True


def _pick(rng, ids, k, weights=None):
    ids = list(ids)
    if not ids or k <= 0:
        return []
    k = min(k, len(ids))
    if weights is None:
        return [int(x) for x in rng.choice(ids, k, replace=False)]
    w = np.array([weights[i] for i in ids], dtype=float)
    return [int(x) for x in rng.choice(ids, k, replace=False, p=w / w.sum())]


def _variants(rng, key, n):
    names, probs = zip(*VARIANTS[key])
    counts = [int(round(p * n)) for p in probs]
    counts[-1] = n - sum(counts[:-1])
    out = [nm for nm, c in zip(names, counts) for _ in range(max(c, 0))]
    out = out[:n] + [names[0]] * max(0, n - len(out))
    rng.shuffle(out)
    return out


def assign(plans, seed, cfg, skip=(), hero_keys=()):
    """Attach constructs (planted, hard negative, noise) to plans. Exact counts, no randomness in the totals."""
    A = cfg["A"]
    N = len(plans)
    rng = rs(seed, 999999)
    F = {pl["idx"]: features(pl, cfg, seed) for pl in plans if pl["idx"] not in skip}
    free = set(F)
    boost = {i: (3.0 if F[i]["fm_boost"] else 1.0) for i in F}
    planted_deals = {}
    order = ["warranty_overlap", "gap_no_benefit", "payment_masking", "late_add_on", "rate_after_approval", "missing_reason",
             "fee_after_acceptance", "duplicate_coverage", "missing_disclosure", "price_outlier"]
    counts = {k: int(round(A["plant_rates"][k] * N)) for k in A["plant_rates"]}
    targets = dict(counts)
    for k in hero_keys:
        counts[k] -= 1
    for key in order:
        cand = [i for i in free if eligible(key, F[i])]
        w = boost if key in ("late_add_on", "payment_masking") else None
        chosen = _pick(rng, cand, counts[key], w)
        for i, var in zip(chosen, _variants(rng, key, len(chosen))):
            plans[i]["constructs"].append(dict(key=key, kind="planted", variant=var))
            planted_deals[i] = key
            free.discard(i)
    # second issues on ~10% of planted deals (different group, never payment_masking, floor(10% of each type))
    second = {k: int(0.10 * targets[k]) for k in counts if k != "payment_masking"}
    for key, n in second.items():
        cand = [i for i, first in planted_deals.items() if first != key and first != "payment_masking"
                and ((first in GROUP_A) != (key in GROUP_A)) and eligible(key, F[i])
                and len(plans[i]["constructs"]) == 1]
        chosen = _pick(rng, cand, n)
        for i, var in zip(chosen, _variants(rng, key, len(chosen))):
            plans[i]["constructs"].append(dict(key=key, kind="planted", variant=var))
    # hard negatives
    per = int(round(A["hard_negative_each"] * N))
    for key in HN_KEYS:
        if key == "hn_heavy_duty":
            cand = [i for i in free if eligible(key, F[i])]
            n = min(per, max(1, int(0.7 * len(cand))))
            chosen = _pick(rng, cand, n)
            for i in chosen:
                opts = [k for k in ("late_add_on", "fee_after_acceptance", "duplicate_coverage", "warranty_overlap", "missing_disclosure")
                        if eligible(k, F[i])]
                if F[i]["financed"]:
                    opts += ["payment_masking"]
                wrapped = str(rng.choice(opts))
                var = _variants(rng, wrapped, 1)[0]
                plans[i]["constructs"].append(dict(key=wrapped, kind="hard_negative", variant=var, hd=True))
                free.discard(i)
            continue
        cand = [i for i in free if eligible(key, F[i])]
        for i in _pick(rng, cand, per):
            plans[i]["constructs"].append(dict(key=key, kind="hard_negative", variant=HN_META[key][1]))
            free.discard(i)
    # noise
    for key, share in (("noise_no_book", A["noise_no_book"]), ("noise_data_entry", A["noise_data_entry"])):
        cand = [i for i in free if eligible(key, F[i])]
        for i in _pick(rng, cand, int(round(share * N))):
            plans[i]["constructs"].append(dict(key=key, kind="noise", variant="no_book_value" if key == "noise_no_book" else "data_entry_correction"))
            free.discard(i)
    return targets


def label_rows(plans, batch_id):
    rows = []
    for pl in plans:
        for c in pl["constructs"]:
            key, kind = c["key"], c["kind"]
            marker = c.get("marker")
            if marker is None:
                raise RuntimeError(f"construct {key} on {pl['deal_number']} has no marker")
            if key.startswith("hn_") or key.startswith("noise_"):
                from .extras import EXTRA_HN
                issue = {**HN_META, **EXTRA_HN}.get(key, (None, None))[0]
                if key == "noise_no_book":
                    issue = "gap_no_benefit"
                elif key == "noise_data_entry":
                    issue = "rate_after_approval"
            else:
                issue = key
            rule = RULE.get(issue)
            if issue == "missing_disclosure":
                rule = DISCLOSURE_RULE.get(c["variant"], rule)
            sev, result = None, "no_fire"
            details = {}
            if kind == "planted":
                sev = SEVERITY[issue]
                result = "outlier" if issue == "price_outlier" else "not_in_effect" if (issue in CARS_TYPES and pl["deal_date"] < CARS_DATE) else "fire"
                if pl["gvwr"] >= 10000 and issue != "price_outlier":
                    # SYNTHETIC_DATA_SPEC 6: any issue on a vehicle of 10,000 lbs GVWR or more is out of scope.
                    result = "not_applicable"
                    details["gvwr_lbs"] = pl["gvwr"]
                    details["scope_rule"] = "heavy_duty_over_10000_lbs"
            elif kind == "hard_negative":
                result = "not_applicable" if c.get("hd") else "no_fire"
                if c.get("hd"):
                    details["gvwr_lbs"] = pl["gvwr"]
                    details["scope_rule"] = "heavy_duty_over_10000_lbs"
            else:
                # The data-entry correction happens before TERMS_ACCEPTED and carries a reason code, so no rule fires:
                # rate_after_approval looks only after acceptance (BACKEND_SPEC 10.4).
                result = "insufficient_data" if key == "noise_no_book" else "no_fire"
                if key == "noise_data_entry":
                    details["review_disposition"] = "data_error"
            for k in ("ltv", "rise", "total_rise", "overlap", "code", "mult", "median"):
                if k in c:
                    details[k] = float(c[k]) if isinstance(c[k], (int, float, Decimal)) else c[k]
            if kind == "hard_negative" and c.get("hd"):
                details["wrapped_issue"] = issue
            rows.append(dict(
                label_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"dealtrace/{batch_id}/{pl['deal_number']}/{key}/{kind}")),
                batch_id=batch_id, deal_number=pl["deal_number"], issue_type=issue, kind=kind, variant=c["variant"],
                expected_rule_key=rule, expected_result=result, planted_seq=marker[0], planted_event_type=marker[1],
                expected_severity=sev if result in ("fire", "not_in_effect") else None,
                exposure_usd=(c.get("exposure") if kind != "hard_negative" else D(0)) or D(0), fi_manager_ref=pl["fm_ref"],
                details=details))
    return rows + secondary_rows(rows)


# Expected secondary findings (user decisions 2026-12-02): the same planted event also breaks a policy check.
# A masking term change has no reason code and is a policy masking case too; a rate raised after acceptance has
# no reason code either. The eval counts these as expected, not as false positives.
SECONDARY = {
    "payment_masking": (("payment_masking", "DT.POLICY.PAYMENT_MASKING"), ("missing_reason", "DT.POLICY.RATE_CHANGE_NO_REASON")),
    "rate_after_approval": (("missing_reason", "DT.POLICY.RATE_CHANGE_NO_REASON"),),
}


def secondary_rows(rows):
    out = []
    for r in rows:
        if r["kind"] != "planted" or r["issue_type"] not in SECONDARY:
            continue
        for issue, rule in SECONDARY[r["issue_type"]]:
            in_scope = r["expected_result"] != "not_applicable"
            out.append(dict(
                label_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"dealtrace/{r['batch_id']}/{r['deal_number']}/{r['issue_type']}/secondary/{rule}")),
                batch_id=r["batch_id"], deal_number=r["deal_number"], issue_type=issue, kind="secondary",
                variant=f"secondary_of_{r['issue_type']}", expected_rule_key=rule,
                expected_result="fire" if in_scope else "not_applicable",
                planted_seq=r["planted_seq"], planted_event_type=r["planted_event_type"],
                expected_severity=SEVERITY[issue] if in_scope else None,
                exposure_usd=r["exposure_usd"] if rule == "DT.POLICY.PAYMENT_MASKING" else D(0),
                fi_manager_ref=r["fi_manager_ref"], details={"primary_label_id": r["label_id"], "primary": r["issue_type"]}))
    return out
