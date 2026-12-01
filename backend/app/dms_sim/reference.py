"""Reference tables + calibration.yaml. All company, make and model names are fictional."""
import json
from pathlib import Path

import pandas as pd
import yaml

CDTFA_URL = "https://cdtfa.ca.gov/taxes-and-fees/rates.aspx?os=os"
CDTFA_AS_OF = "2026-10-01"

DEALERS = [
    # code, name, city, tax_rate (CDTFA, effective 2026-10-01), volume_weight
    ("HM-SJ", "Harborline Motors San Jose", "San Jose", 10.000, 0.25),
    ("HM-FR", "Harborline Motors Fresno", "Fresno", 8.350, 0.15),
    ("BA-OAK", "Bayview Auto Oakland", "Oakland", 10.750, 0.20),
    ("SV-SAC", "Sierra Vista Auto Sacramento", "Sacramento", 8.750, 0.18),
    ("CM-SD", "Coastline Motors San Diego", "San Diego", 7.750, 0.22),
]

TIERS = ["super_prime", "prime", "near_prime", "subprime"]

LENDERS = [
    dict(lender_ref="PCCU", name="Pacific Crest Credit Union", type="credit_union",
         tiers_served=["super_prime", "prime", "near_prime"], max_term_months=84, max_ltv=1.25,
         offset=-0.35),
    dict(lender_ref="SAF", name="Summit Auto Finance", type="finance_company",
         tiers_served=["super_prime", "prime", "near_prime", "subprime"], max_term_months=84, max_ltv=1.40,
         offset=0.00),
    dict(lender_ref="GBB", name="Golden Bay Bank", type="bank",
         tiers_served=["prime", "near_prime", "subprime"], max_term_months=84, max_ltv=1.30,
         offset=0.30),
]
# base buy rates by condition and tier (assumption, tuned to the APR targets)
BASE_BUY = {
    "new": {"super_prime": 5.15, "prime": 6.15, "near_prime": 8.15, "subprime": 11.75},
    "used": {"super_prime": 6.65, "prime": 8.35, "near_prime": 11.35, "subprime": 15.85},
}
APPROVAL = {"super_prime": 0.97, "prime": 0.92, "near_prime": 0.80, "subprime": 0.62}  # informational in v1

# segment: (anchor msrp, body_type, gvwr_lbs, d1, dl, new_weight, used_weight)
SEGMENTS = {
    "compact_car":      (28030, "sedan",   4300, 0.23, 0.125, 0.06, 0.13),
    "midsize_car":      (36000, "sedan",   4800, 0.23, 0.125, 0.05, 0.10),
    "compact_suv":      (38000, "suv",     5000, 0.21, 0.115, 0.19, 0.25),
    "midsize_suv":      (50570, "suv",     6100, 0.21, 0.115, 0.25, 0.21),
    "fullsize_suv":     (68500, "suv",     7200, 0.22, 0.125, 0.08, 0.05),
    "premium_suv":      (66000, "suv",     6000, 0.25, 0.135, 0.10, 0.05),
    "premium_sedan":    (58000, "sedan",   5000, 0.26, 0.145, 0.04, 0.03),
    "minivan":          (46500, "van",     6000, 0.22, 0.125, 0.03, 0.04),
    "fullsize_pickup":  (67912, "pickup",  7000, 0.19, 0.105, 0.18, 0.13),
    "hd_pickup":        (78000, "pickup", 10800, 0.19, 0.105, 0.02, 0.01),
}
# (make code, make, [(line code, line name, segment)])
LINES = [
    ("AR", "Arden",   [("CRS", "Corsa", "compact_car"), ("RDG", "Ridge", "compact_suv"),
                       ("VAL", "Vale", "midsize_suv"), ("TIT", "Titan HD", "hd_pickup")]),
    ("CV", "Corvane", [("SWF", "Swift", "compact_car"), ("TRL", "Trail", "compact_suv"),
                       ("ATL", "Atlas", "fullsize_pickup"), ("GRV", "Grandview", "fullsize_suv")]),
    ("HL", "Halden",  [("MIR", "Mira", "midsize_car"), ("CRO", "Cross", "compact_suv"),
                       ("PEK", "Peak", "midsize_suv"), ("VOY", "Voyager", "minivan")]),
    ("NV", "Novaro",  [("LUM", "Lumen", "midsize_car"), ("AXS", "Axis", "premium_suv"),
                       ("STR", "Strato", "premium_sedan"), ("RNG", "Rancher", "fullsize_pickup")]),
    ("VT", "Velta",   [("ZIP", "Zip", "compact_car"), ("ORB", "Orbit", "midsize_suv"),
                       ("FRG", "Forge", "fullsize_pickup"), ("RGT", "Regent", "premium_suv")]),
]
TRIMS = [("LX", 0.95), ("EX", 1.06)]

PRODUCTS = [
    dict(product_code="VSC", product_type="vehicle_service_contract", provider="DriveCare", alt_providers="",
         term_options="36|48|60|72|84", price_min=1800, price_max=4200, cost_ratio_min=0.50, cost_ratio_max=0.60,
         financed_only=False, eligibility="any vehicle",
         max_benefit_rule="mechanical repairs after manufacturer coverage ends"),
    dict(product_code="GAP", product_type="guaranteed_asset_protection", provider="ShieldPoint", alt_providers="",
         term_options="matches loan term", price_min=600, price_max=1200, cost_ratio_min=0.25, cost_ratio_max=0.40,
         financed_only=True, eligibility="financed deals only",
         max_benefit_rule="covers balance minus book value, up to 150% LTV"),
    dict(product_code="PAINT_FABRIC", product_type="paint_and_fabric_protection", provider="ClearGuard", alt_providers="",
         term_options="36|60", price_min=400, price_max=1200, cost_ratio_min=0.25, cost_ratio_max=0.40,
         financed_only=False, eligibility="any vehicle", max_benefit_rule="cosmetic damage and stain repair"),
    dict(product_code="PREPAID_MAINT", product_type="prepaid_maintenance", provider="Mainline Care", alt_providers="",
         term_options="24|36|48", price_min=600, price_max=1500, cost_ratio_min=0.45, cost_ratio_max=0.60,
         financed_only=False, eligibility="any vehicle", max_benefit_rule="scheduled maintenance visits"),
    dict(product_code="TIRE_WHEEL", product_type="tire_and_wheel", provider="TreadSafe", alt_providers="RimShield",
         term_options="36|48|60", price_min=500, price_max=1200, cost_ratio_min=0.30, cost_ratio_max=0.45,
         financed_only=False, eligibility="any vehicle", max_benefit_rule="tire and wheel road-hazard repair or replacement"),
    dict(product_code="THEFT_ETCH", product_type="theft_deterrent", provider="TraceLock", alt_providers="",
         term_options="36|60", price_min=200, price_max=600, cost_ratio_min=0.20, cost_ratio_max=0.35,
         financed_only=False, eligibility="any vehicle", max_benefit_rule="theft deterrent and recovery payout"),
]

TARGETS = {
    "new_avg_transaction_price": dict(value=51109, tol_pct=5, source="Kelley Blue Book, Oct 2026", as_of="2026-10"),
    "new_avg_msrp": dict(value=52933, tol_pct=5, source="Kelley Blue Book, Oct 2026", as_of="2026-10"),
    "new_incentive_share_of_msrp": dict(value=0.068, tol_pct=5, source="Kelley Blue Book / ConsumerAffairs, Oct 2026", as_of="2026-10",
                                       note="measured as (MSRP - price) / MSRP"),
    "used_avg_price": dict(value=27133, tol_pct=5, source="Cox Automotive (listing), Oct 2026", as_of="2026-10"),
    "new_amount_financed": dict(value=44664, tol_pct=7, source="Edmunds, Q3 2026", as_of="2026-Q3"),
    "new_apr": dict(value=7.0, tol_abs=0.5, source="Edmunds, Q3 2026", as_of="2026-Q3"),
    "new_term_months": dict(value=70.5, tol_abs=1.5, source="Edmunds, Q3 2026", as_of="2026-Q3"),
    "new_monthly_payment": dict(value=787, tol_pct=7, source="Edmunds, Q3 2026", as_of="2026-Q3",
                                note="tolerance not stated in spec; same 7% as amount financed"),
    "new_down_payment": dict(value=5554, tol_pct=7, source="Edmunds, Q3 2026", as_of="2026-Q3",
                             note="tolerance not stated in spec; same 7% as amount financed"),
    "new_share_84_plus": dict(value=0.255, tol_abs=0.03, source="Edmunds, Q3 2026", as_of="2026-Q3"),
    "used_amount_financed": dict(value=30703, tol_pct=7, source="Edmunds via Fortune, Oct 2026", as_of="2026-10"),
    "used_apr": dict(value=10.6, tol_abs=0.7, source="Edmunds via Fortune, Oct 2026", as_of="2026-10"),
    "used_term_months": dict(value=67.9, tol_abs=1.5, source="Experian, Q2 2026", as_of="2026-Q2"),
    "new_credit_score": dict(value=751, tol_abs=15, source="Experian, Q2 2026", as_of="2026-Q2"),
    "used_credit_score": dict(value=688, tol_abs=15, source="Experian, Q2 2026", as_of="2026-Q2"),
    "fi_gross_per_deal": dict(value=1989, tol_pct=15, source="StoneEagle, H1 2026", as_of="2026-H1"),
    "products_per_deal": dict(value=1.55, tol_abs=0.10, source="StoneEagle, H1 2026", as_of="2026-H1"),
    "vsc_penetration": dict(value=0.45, tol_abs=0.03, source="StoneEagle, Q1 2026", as_of="2026-Q1"),
    "gap_penetration": dict(value=0.39, tol_abs=0.03, source="F&I and Showroom on StoneEagle H1 2026", as_of="2026-H1"),
    "doc_fee": dict(value=85, tol_abs=0, source="DMV manual 3.030 (private industry partner dealers); SB 791 increase vetoed", as_of="2026"),
}
TARGET_ORDER = ["VSC", "GAP", "PAINT_FABRIC", "PREPAID_MAINT", "TIRE_WHEEL"]

ASSUMPTIONS = {
    "new_share": 0.45, "cash_share": 0.20, "trade_rate": 0.35, "trade_rate_new": 0.62, "trade_rate_used": 0.12,
    "aim_new_price": 49600, "aim_used_price": 28100, "aim_down_new": 5554, "aim_down_used": 3000,
    "down_scale_new": 1.0, "down_scale_used": 1.0, "trade_neg_equity_share": 0.20,
    "pen_paint_fabric": 0.25, "pen_prepaid_maint": 0.20, "pen_tire_wheel": 0.18, "pen_theft": 0.08,
    "product_removed_share": 0.04, "markup_zero_share": 0.20, "markup_max_pts": 2.0,
    "down_mean_new": 5554, "down_mean_used": 3000, "down_zero_share": 0.15, "down_sigma": 0.7,
    "incentive_mean": 0.068, "incentive_sd": 0.02,
    "used_age_mean": 4, "used_depr_factor_lo": 0.90, "used_depr_factor_hi": 1.05, "used_markup_lo": 1.03, "used_markup_hi": 1.12,
    "new_book_share": 0.97, "doc_fee": 85, "dmv_fee_lo": 350, "dmv_fee_hi": 900,
    "reserve_share": 0.75, "gap_cap_ltv": 1.5, "gap_min_ltv": 0.85,
    "vsc_pen_gross": 0.4688, "gap_pen_of_eligible": 0.64,
    "used_price_scale": 1.0, "new_price_scale": 1.0,
    "deal_start": "2026-09-01", "deal_end": "2026-11-30", "cars_act_effective": "2026-10-01",
    "weekend_weight": 1.4, "online_share": 0.15,
    "decision_approved": 0.85, "decision_conditional": 0.10, "decision_declined": 0.05,
    "restructure_share": 0.15, "cancel_share_eligible": 0.02, "unwind_share": 0.01,
    "hd_share_note": 0.02,
    "term_new": {"36": 0.03, "48": 0.05, "60": 0.17, "72": 0.495, "84": 0.255},
    "term_used": {"36": 0.05, "48": 0.08, "60": 0.20, "72": 0.47, "84": 0.20},
    "plant_rates": {  # share of deals (spec section 6)
        "late_add_on": 0.020, "fee_after_acceptance": 0.010, "payment_masking": 0.015, "rate_after_approval": 0.010,
        "missing_reason": 0.010, "duplicate_coverage": 0.005, "warranty_overlap": 0.010, "gap_no_benefit": 0.010,
        "missing_disclosure": 0.005, "price_outlier": 0.010},
    "second_issue_share": 0.10, "hard_negative_each": 0.0115, "noise_no_book": 0.02, "noise_data_entry": 0.01,
    "hd_planted_share": 0.006,
}


def build_vehicle_catalog() -> pd.DataFrame:
    rows = []
    for mk, make, lines in LINES:
        for lc, name, seg in lines:
            anchor, body, gvwr, d1, dl, _, _ = SEGMENTS[seg]
            for trim, mult in TRIMS:
                rows.append(dict(model_code=f"{mk}-{lc}-{trim}", make=make, model=name, trim=trim, segment=seg,
                                 body_type=body, msrp_base=round(anchor * mult), gvwr_lbs=gvwr + (200 if trim == "EX" else 0) if seg != "hd_pickup" else gvwr + (300 if trim == "EX" else 0),
                                 basic_warranty_months=36, basic_warranty_miles=36000,
                                 powertrain_warranty_months=60, powertrain_warranty_miles=60000,
                                 depreciation_y1=d1, depreciation_later=dl))
    return pd.DataFrame(rows)


def build_dealers() -> pd.DataFrame:
    return pd.DataFrame([dict(dealer_code=c, name=n, city=city, dmv_partner=True, doc_fee=85, tax_rate=t,
                              tax_rate_as_of=CDTFA_AS_OF, volume_weight=w, timezone="America/Los_Angeles")
                         for c, n, city, t, w in DEALERS])


def build_lenders() -> pd.DataFrame:
    rows = []
    for L in LENDERS:
        buy = {cond: {t: round(BASE_BUY[cond][t] + L["offset"], 3) for t in TIERS if t in L["tiers_served"]} for cond in BASE_BUY}
        appr = {t: APPROVAL[t] for t in L["tiers_served"]}
        rows.append(dict(lender_ref=L["lender_ref"], name=L["name"], type=L["type"], tiers_served="|".join(L["tiers_served"]),
                         max_term_months=L["max_term_months"], max_ltv=L["max_ltv"],
                         buy_rate_by_tier=json.dumps(buy, sort_keys=True), approval_rate_by_tier=json.dumps(appr, sort_keys=True)))
    return pd.DataFrame(rows)


def write_reference(root: Path):
    root = Path(root)
    (root / "data" / "reference").mkdir(parents=True, exist_ok=True)
    ref = root / "data" / "reference"
    build_dealers().to_csv(ref / "dealers.csv", index=False)
    build_lenders().to_csv(ref / "lenders.csv", index=False)
    pd.DataFrame(PRODUCTS).to_csv(ref / "product_catalog.csv", index=False)
    build_vehicle_catalog().to_csv(ref / "vehicle_catalog.csv", index=False)
    cal = {
        "version": 1,
        "notes": "Targets carry source, as_of and tolerance. Everything under assumptions is an assumption (assumption: true) "
                 "and is labelled as such in any report.",
        "sales_tax": {"source": CDTFA_URL, "as_of": CDTFA_AS_OF,
                      "note": "CDTFA city rates effective 2026-10-01 applied to ALL deals (Jul-Nov 2026). Rates for Jul-Sep may differ; "
                              "taxable base is the vehicle price only (matches the spec's example deal); confirm taxability of fees and "
                              "trade-in treatment with CDTFA before relying on tax amounts."},
        "targets": TARGETS,
        "product_penetration_order": TARGET_ORDER,
        "assumptions": {k: {"value": v, "assumption": True} for k, v in ASSUMPTIONS.items()},
        "deviations_from_spec": [
            "down_mean_used is 3000, not the spec's 4000: with used price at the Cox target and used trade-in share low, a 4000 used down payment "
            "cannot reach the Edmunds used amount-financed target ($30,703 +/- 7%). Both are marked as assumptions in the spec.",
            "trade-in share is 62% of new and 12% of used deals (35% overall) so the new and used amount-financed targets are both reachable.",
            "Each batch is calibrated in two passes: prices and financed down payments are rescaled to the aim_* values (inside the target "
            "tolerances) so sampling noise in a 1,000-deal batch cannot push the averages outside tolerance. Seeds and RNG streams are unchanged.",
        ],
    }
    (root / "data" / "calibration.yaml").write_text(yaml.safe_dump(cal, sort_keys=False, allow_unicode=True))


def load_cfg(root: Path) -> dict:
    cal = yaml.safe_load((Path(root) / "data" / "calibration.yaml").read_text())
    a = {k: v["value"] for k, v in cal["assumptions"].items()}
    ref = Path(root) / "data" / "reference"
    return dict(cal=cal, A=a, targets=cal["targets"],
                dealers=pd.read_csv(ref / "dealers.csv"), lenders=pd.read_csv(ref / "lenders.csv"),
                products=pd.read_csv(ref / "product_catalog.csv", keep_default_na=False), vehicles=pd.read_csv(ref / "vehicle_catalog.csv"))


if __name__ == "__main__":
    write_reference(Path(__file__).resolve().parents[1])
