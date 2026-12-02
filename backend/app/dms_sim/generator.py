"""Deal, product and event generator. numpy.random.Generator only; every random stream is derived from (seed, deal index)."""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import numpy as np

from . import calc
from .calc import D, money

PT = ZoneInfo("America/Los_Angeles")
UTC = timezone.utc
PCODES = ["VSC", "GAP", "PAINT_FABRIC", "PREPAID_MAINT", "TIRE_WHEEL", "THEFT_ETCH"]
VSC_MILES = {36: 36000, 48: 48000, 60: 60000, 72: 75000, 84: 100000}
MAINT_MILES = {24: 24000, 36: 36000, 48: 48000}
LETTERS = "ABCDEFGHJKLMNPRSTUVWXYZ"  # no I, O, Q
VIN_CHARS = "0123456789ABCDEFGHJKLMNPRSTUVWXYZ"
CARS_DATE = date(2026, 10, 1)


# Catalog product_code (reference/product_catalog.csv) -> spec 5.3 product_type.
PTYPE = {"VSC": "VSC", "GAP": "GAP", "PAINT_FABRIC": "APPEARANCE", "PREPAID_MAINT": "MAINTENANCE",
         "TIRE_WHEEL": "TIRE_WHEEL", "THEFT_ETCH": "THEFT"}


def R(x):
    """Rate as the catalog wants it: a string with 3 decimals, from a float or Decimal (never a float in payloads)."""
    return f"{Decimal(str(x)).quantize(Decimal('0.001'))}"


def initials3(s):
    """'M.A.' -> 'MA' (customer_initials is at most 3 letters)."""
    return "".join(ch for ch in s if ch.isalpha())[:3]


def rs(seed, *keys):
    return np.random.default_rng(np.random.SeedSequence([seed, *keys]))


def choice_w(rng, items, weights):
    w = np.array(weights, dtype=float)
    return items[int(rng.choice(len(items), p=w / w.sum()))]


def iso(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def jp(o):
    """Payload -> JSON-safe (money as strings with 2 decimals), keys sorted."""
    if isinstance(o, Decimal):
        return f"{o:.2f}"
    if isinstance(o, dict):
        return {k: jp(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jp(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        raise TypeError(f"float in event payload: {o!r}; use Decimal or R()")
    return o


def tier_of(score):
    return "super_prime" if score >= 781 else "prime" if score >= 661 else "near_prime" if score >= 601 else "subprime"


def mid_price(cat):
    return (cat["price_min"] + cat["price_max"]) / 2


# ---------------------------------------------------------------- planning (pass 1)
def make_calendar(cfg):
    A = cfg["A"]
    d0, d1 = date.fromisoformat(A["deal_start"]), date.fromisoformat(A["deal_end"])
    days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    w = np.array([A["weekend_weight"] if d.weekday() >= 5 else 1.0 for d in days])
    return days, w / w.sum()


def draw_product(rng, cat, code, price_v, term_loan, wr_months, condition):
    terms = [int(x) for x in str(cat["term_options"]).split("|")] if code != "GAP" else [term_loan]
    if code == "VSC":
        term = int(choice_w(rng, terms, [0.10, 0.20, 0.30, 0.25, 0.15]))
    elif code == "GAP":
        term = int(term_loan)
    else:
        term = int(rng.choice(terms))
    f = (float(price_v) / 40000.0) ** 0.3
    if code == "VSC":
        f *= (term / 60.0) ** 0.7
    x = mid_price(cat) * f * rng.normal(1.0, 0.12)
    price = int(round(min(max(x, cat["price_min"]), cat["price_max"])))
    cost = money(D(price) * D(float(rng.uniform(cat["cost_ratio_min"], cat["cost_ratio_max"]))))
    miles = VSC_MILES.get(term) if code == "VSC" else MAINT_MILES.get(term) if code == "PREPAID_MAINT" else None
    consent = "e_signature" if rng.random() < 0.8 else "wet_signature"
    overlap = None
    if code == "VSC":
        overlap = int(min(term, wr_months, rng.integers(0, 13)))
    return dict(code=code, offered=True, sold=False, removed=False, late=False, dup=False, price=D(price), cost=cost,
                term_months=term, term_miles=miles, consent_method=consent, provider=cat["provider"], vsc_overlap=overlap,
                gap_payout=None)


def build_plan(i, seed, cfg, cal, deal_start):
    A = cfg["A"]
    rng = rs(seed, i)
    pl = dict(idx=i, deal_number=f"DT-{deal_start + i}", constructs=[], is_hero=False)
    dealers = cfg["dealers"]
    di = int(rng.choice(len(dealers), p=(dealers.volume_weight / dealers.volume_weight.sum()).values))
    dl = dealers.iloc[di]
    pl.update(dealer_code=dl.dealer_code, tax_rate=D(dl.tax_rate), doc_fee=D(dl.doc_fee))
    pl["channel"] = "online" if rng.random() < A["online_share"] else "showroom"
    pl["fm_ref"] = f"FM-0{int(rng.integers(1, 3))}"
    pl["sp_ref"] = f"SP-{int(rng.integers(1, 9)):02d}"
    days, dp = cal
    d = days[int(rng.choice(len(days), p=dp))]
    minute = int(rng.integers(9 * 60, 20 * 60))
    local = datetime(d.year, d.month, d.day, minute // 60, minute % 60, int(rng.integers(0, 60)), tzinfo=PT)
    pl["created"] = local.astimezone(UTC)
    pl["deal_date"] = d
    n_init = 3 if rng.random() < 0.10 else 2
    pl["initials"] = ".".join(LETTERS[int(k)] for k in rng.integers(0, len(LETTERS), n_init)) + "."
    pl["cust_state"] = "CA" if rng.random() < 0.97 else str(rng.choice(["NV", "AZ", "OR"]))
    new = rng.random() < A["new_share"]
    pl["condition"] = "new" if new else "used"
    score = int(np.clip(round(rng.normal(751 if new else 688, 65)), 500, 850))
    pl["credit_score"], pl["tier"] = score, tier_of(score)
    # --- vehicle
    segs = list(__import__("app.dms_sim.reference", fromlist=["SEGMENTS"]).SEGMENTS.items())
    seg = choice_w(rng, [s[0] for s in segs], [s[1][5 if new else 6] for s in segs])
    veh = cfg["vehicles"]
    rows = veh[veh.segment == seg]
    vr = rows.iloc[int(rng.integers(0, len(rows)))]
    msrp = int(round(float(vr.msrp_base) * (1 + rng.uniform(-0.08, 0.08)) * (A["new_price_scale"] if new else A["used_price_scale"]), -1))
    if new:
        age = 0
        my = 2026 if rng.random() < 0.7 else 2027
        odo = int(rng.integers(5, 51))
        in_service = 0
    else:
        age = int(min(10, 1 + rng.poisson(A["used_age_mean"] - 1)))
        my = 2026 - age
        odo = int(max(1500, round(age * rng.normal(12500, 3000), -1)))
        in_service = max(6, age * 12 + int(rng.integers(-5, 6)))
    wr_m = 36 if new else max(0, 36 - in_service)
    wr_mi = max(0, 36000 - odo)
    vin = "SYN" + "".join(VIN_CHARS[int(k)] for k in rng.integers(0, len(VIN_CHARS), 8)) + f"{i:06d}"
    pl.update(model_code=vr.model_code, make=vr.make, model=vr.model, trim=vr.trim, segment=seg, model_year=my, vin=vin,
              odometer=odo, msrp=D(msrp), gvwr=int(vr.gvwr_lbs), wr_months=wr_m, wr_miles=wr_mi, age=age,
              d1=float(vr.depreciation_y1), dl=float(vr.depreciation_later))
    if new:
        inc = float(np.clip(rng.normal(A["incentive_mean"], A["incentive_sd"]), 0.0, 0.15))
        price = int(round(msrp * (1 - inc)))
        book = money(D(price) * D(A["new_book_share"]))
    else:
        book_f = msrp * (1 - pl["d1"]) * (1 - pl["dl"]) ** (age - 1) * float(rng.uniform(A["used_depr_factor_lo"], A["used_depr_factor_hi"]))
        book = money(D(round(book_f, 2)))
        price = int(round(float(book) * float(rng.uniform(A["used_markup_lo"], A["used_markup_hi"]))))
    pl["price"], pl["book"] = D(price), book
    # quotes (each later quote is 0-4% lower; the last quote is the accepted price)
    k = int(rng.choice([1, 2, 3], p=[0.4, 0.4, 0.2]))
    quotes = [price]
    for _ in range(k - 1):
        quotes.insert(0, int(round(quotes[0] / (1 - rng.uniform(0.0, 0.04)))))
    pl["quotes"] = quotes
    # --- fees, trade, finance
    base = 350 + 550 * float(np.clip((price - 15000) / 60000.0, 0, 1))
    dmv = int(round(float(np.clip(base * rng.uniform(0.9, 1.1), A["dmv_fee_lo"], A["dmv_fee_hi"]))))
    pl["dmv"] = D(dmv)
    pl["dmv_initial"] = D(dmv)
    pl["extra_fees"] = []
    pl["trade_acv"] = pl["trade_payoff"] = None
    if rng.random() < (A["trade_rate_new"] if new else A["trade_rate_used"]):
        acv = int(round(price * rng.uniform(0.3, 0.6) / 50) * 50)
        u = rng.random()
        if u < 0.30:
            payoff = 0
        elif u < 0.30 + A["trade_neg_equity_share"]:
            payoff = int(round(acv * rng.uniform(1.05, 1.30) / 50) * 50)
        else:
            payoff = int(round(acv * rng.uniform(0.2, 0.95) / 50) * 50)
        pl["trade_acv"], pl["trade_payoff"] = D(acv), D(payoff)
    financed = rng.random() >= A["cash_share"]
    pl["financed"] = bool(financed)
    pl["lender"] = pl["buy_rate"] = pl["markup"] = pl["apr"] = None
    pl["term"] = pl["term_prop"] = None
    pl["lender_path"] = []
    tt = A["term_new"] if new else A["term_used"]
    if financed:
        lend = cfg["lenders"]
        serving = [r for r in lend.itertuples() if pl["tier"] in r.tiers_served.split("|")]
        lw = {"PCCU": 0.40, "SAF": 0.35, "GBB": 0.25}
        l1 = choice_w(rng, serving, [lw[r.lender_ref] for r in serving])
        u = rng.random()
        path = []
        if u < A["decision_declined"]:
            others = [r for r in serving if r.lender_ref != l1.lender_ref]
            l2 = choice_w(rng, others, [lw[r.lender_ref] for r in others])
            path = [(l1.lender_ref, "declined"), (l2.lender_ref, "approved" if rng.random() < 0.9 else "conditional")]
            final = l2
        else:
            dec = "approved" if u < A["decision_declined"] + A["decision_approved"] else "conditional"
            path = [(l1.lender_ref, dec)]
            final = l1
        pl["lender_path"], pl["lender"] = path, final.lender_ref
        buy = json.loads(final.buy_rate_by_tier)[pl["condition"]][pl["tier"]] + rng.normal(0, 0.25)
        pl["buy_rate"] = round(round(buy / 0.125) * 0.125, 3)
        pl["markup"] = 0.0 if rng.random() < A["markup_zero_share"] else float(rng.integers(1, 9)) * 0.25
        pl["apr"] = round(pl["buy_rate"] + pl["markup"], 3)
        terms = [int(x) for x in tt.keys()]
        pl["term"] = int(choice_w(rng, terms, list(tt.values())))
    dm = (A["down_mean_new"] * A["down_scale_new"]) if new else (A["down_mean_used"] * A["down_scale_used"])
    pl["down"] = D(0)
    # --- products (non-GAP first, GAP after LTV is known)
    prods = {}
    pens = dict(VSC=A["vsc_pen_gross"], PAINT_FABRIC=A["pen_paint_fabric"], PREPAID_MAINT=A["pen_prepaid_maint"],
                TIRE_WHEEL=A["pen_tire_wheel"], THEFT_ETCH=A["pen_theft"])
    cats = {r["product_code"]: r for r in cfg["products"].to_dict("records")}
    keep = 1 - A["product_removed_share"]
    for code in PCODES:
        if code == "GAP" and not financed:
            continue
        pr = draw_product(rng, cats[code], code, price, pl["term"] or 72, wr_m, pl["condition"])
        if code != "GAP":
            p_gross = pens[code] / keep if code != "VSC" else pens[code]
            pr["sold"] = bool(rng.random() < p_gross)
            if pr["sold"] and rng.random() < A["product_removed_share"]:
                pr["sold"], pr["removed"] = False, True
        prods[code] = pr
    pl["prods"] = prods
    pl["extra_products"] = []
    # down payment
    if financed:
        if rng.random() < A["down_zero_share"]:
            down = 0
        else:
            m_nz = dm / (1 - A["down_zero_share"])
            mu = np.log(m_nz) - A["down_sigma"] ** 2 / 2
            down = int(round(min(rng.lognormal(mu, A["down_sigma"]), price * 0.5) / 50) * 50)
        pl["down"] = D(down)
    # GAP decision (needs LTV)
    if financed:
        g = prods["GAP"]
        x = dm_math(pl, gap_in=True)
        ltv = float(x["A"] / book) if book else None
        g["gap_payout"] = calc.gap_max_payout(x["A"], pl["apr"], pl["term"], book, pl["d1"], pl["dl"], A["gap_cap_ltv"])
        eligible = ltv is not None and ltv > A["gap_min_ltv"] and g["gap_payout"] > 0
        if eligible and rng.random() < A["gap_pen_of_eligible"] / keep:
            g["sold"] = True
            if rng.random() < A["product_removed_share"]:
                g["sold"], g["removed"] = False, True
    pl["restructure"] = None
    if financed and rng.random() < A["restructure_share"]:
        if rng.random() < 0.5 or float(pl["down"]) == 0:
            alts = [t for t in (36, 48, 60, 72, 84) if t != pl["term"]]
            near = sorted(alts, key=lambda t: abs(t - pl["term"]))[:2]
            pl["restructure"] = dict(kind="term", prop=int(rng.choice(near)))
        else:
            pl["restructure"] = dict(kind="down", prop=int(max(0, round((float(pl["down"]) - rng.uniform(250, 2000)) / 50) * 50)))
    pl["post"] = {}
    pl["flags"] = {}
    return pl


def in_contract(pl, accept_stage=False):
    out = [p for p in pl["prods"].values() if p["sold"] and not p["removed"] and not (accept_stage and p["late"])]
    out += [p for p in pl["extra_products"] if p["sold"] and not (accept_stage and p["late"])]
    return out


def dm_math(pl, gap_in=False, accept_stage=False, **ov):
    """Derived money for a plan. gap_in forces the GAP product into the totals (used for the eligibility check)."""
    price = ov.get("price", pl["price"])
    fees = pl["doc_fee"] + ov.get("dmv", pl["dmv"]) + sum((f[1] for f in pl["extra_fees"]), D(0)) * (0 if ov.get("no_extra") else 1)
    tax = money(D(price) * pl["tax_rate"] / D(100))
    prods = in_contract(pl, accept_stage)
    ptot = sum((p["price"] for p in prods), D(0))
    if gap_in and "GAP" in pl["prods"] and not pl["prods"]["GAP"]["sold"]:
        ptot += pl["prods"]["GAP"]["price"]
    down = ov.get("down", pl["down"])
    acv, pay = pl["trade_acv"] or D(0), pl["trade_payoff"] or D(0)
    if pl["financed"]:
        A = calc.amount_financed(price, fees, tax, ptot, down, acv, pay)
    else:
        total_due = money(D(price) + fees + tax + ptot - (acv - pay))
        A = D(0)
    out = dict(price=D(price), fees=fees, tax=tax, ptot=ptot, A=A, down=down,
               total_due=money(D(price) + fees + tax + ptot - (acv - pay)))
    if pl["financed"]:
        apr, term = ov.get("apr", pl["apr"]), ov.get("term", pl["term"])
        out.update(calc.loan(A, apr, term))
    return out


# ---------------------------------------------------------------- constructs: plan-level changes (pass 2)
def _amt(pl, ptot, down=None, price=None, fees=None):
    price = pl["price"] if price is None else price
    fees = (pl["doc_fee"] + pl["dmv"]) if fees is None else fees
    tax = money(D(price) * pl["tax_rate"] / D(100))
    return calc.amount_financed(price, fees, tax, ptot, pl["down"] if down is None else down,
                                pl["trade_acv"] or 0, pl["trade_payoff"] or 0)


def fix_min_financed(pl, floor=3000):
    if not pl["financed"]:
        return
    x = dm_math(pl)
    if x["A"] < floor:
        pl["down"] = max(D(0), pl["down"] - (D(floor) - x["A"]))
        pl["down"] = D(int(round(float(pl["down"]) / 50) * 50))
        x = dm_math(pl)
        if x["A"] < floor:
            pl["trade_acv"] = pl["trade_payoff"] = None



def mask_search(pl, cats, rng, mode, attempts):
    """Find products + term extension where the payment rises < 4% (or falls) while the total of payments rises > $3,000."""
    cand_codes = ["VSC", "PAINT_FABRIC", "PREPAID_MAINT", "TIRE_WHEEL", "THEFT_ETCH"]
    price = pl["price"]
    for attempt in range(attempts):
        markup, apr = (pl["markup"], pl["apr"]) if attempt < attempts // 2 else (0.0, pl["buy_rate"])
        t0 = int(rng.choice([60, 72]))
        t1 = t0 + 12
        k = int(rng.choice([2, 3]))
        codes = [str(x) for x in rng.choice(cand_codes, k, replace=False)]
        newp = {cd: draw_product(rng, cats[cd], cd, price, t1, pl["wr_months"], pl["condition"]) for cd in codes}
        ptot = sum((newp[cd]["price"] for cd in codes), D(0))
        a0 = _amt(pl, D(0))
        a1 = _amt(pl, ptot)
        if a0 <= 0:
            continue
        l0 = calc.loan(a0, pl["buy_rate"], t0)
        l1 = calc.loan(a1, apr, t1)
        rise = float(l1["monthly_payment"] / l0["monthly_payment"]) - 1
        trise = float(l1["total_of_payments"] - l0["total_of_payments"])
        if mode == "near":
            good = (0.035 <= rise < 0.04 and trise > 3000) or (-0.10 <= rise < 0.04 and 3000 < trise <= 3300)
        elif mode == "clear":
            good = -0.05 <= rise <= 0.03 and trise > 3300
        else:
            good = rise < 0.04 and trise > 3000
        if good:
            return dict(mode=mode, t0=t0, t1=t1, codes=codes, newp=newp, rise=rise, trise=trise, markup=markup, apr=apr)
    return None


def apply_construct(pl, c, cfg, seed):
    """Mutates the plan for one construct. Deterministic per (seed, deal, construct key)."""
    rng = rs(seed, pl["idx"], 3, abs(hash(c["key"])) % 10000 if False else sum(map(ord, c["key"])))
    A = cfg["A"]
    cats = {r["product_code"]: r for r in cfg["products"].to_dict("records")}
    key, pr = c["key"], pl["prods"]
    price, wr = pl["price"], pl["wr_months"]

    def fresh(code, term=None):
        return draw_product(rng, cats[code], code, price, term or pl["term"] or 72, wr, pl["condition"])

    if key == "late_add_on":
        cands = [k for k in ("VSC", "PAINT_FABRIC") if not pr[k]["sold"]]
        code = str(rng.choice(cands))
        pr[code]["sold"], pr[code]["removed"] = True, False
        if c["variant"] == "after_terms":
            pr[code]["late"] = True
        else:
            pr[code]["consent_method"] = str(rng.choice(["verbal_only", ""])) or None
        c["code"] = code
    elif key == "fee_after_acceptance":
        fees = [("dealer_prep", D(495)), ("etching", D(299))]
        pl["extra_fees"] = [fees[int(rng.integers(0, 2))]] if c["variant"] == "one_fee" else fees
    elif key == "payment_masking":
        mode = "near" if c["variant"] == "near_threshold" else "clear"
        sol = mask_search(pl, cats, rng, mode, 500) or mask_search(pl, cats, rng, "relaxed", 300) or pl.get("_mask_relaxed")
        if sol is None:
            raise RuntimeError(f"could not plant payment_masking on deal {pl['idx']}")
        if sol["mode"] == "relaxed":
            c["variant"] = "near_threshold" if (0.035 <= sol["rise"] < 0.04 or sol["trise"] <= 3300) else "clear"
        for cd in pr:
            pr[cd]["sold"] = False
            pr[cd]["removed"] = False
        for cd in sol["codes"]:
            pr[cd] = sol["newp"][cd]
            pr[cd]["sold"] = True
        pl["markup"], pl["apr"] = sol["markup"], sol["apr"]
        pl["term_prop"], pl["term"] = sol["t0"], sol["t1"]
        pl["restructure"] = None
        c.update(rise=sol["rise"], total_rise=sol["trise"])
    elif key == "rate_after_approval":
        pl["post"]["rate_up"] = 0.5 if c["variant"] == "small" else float(rng.choice([1.5, 1.75, 2.0]))
    elif key == "missing_reason":
        d = float(rng.integers(1, 5)) * 0.25
        if c["variant"] == "decrease" and pl["apr"] - d < 2.5:
            c["variant"] = "increase"
        pl["mr_delta"] = d if c["variant"] == "increase" else -d
        pl["apr_markup"] = pl["apr"]
        pl["apr"] = round(pl["apr"] + pl["mr_delta"], 3)
    elif key == "duplicate_coverage":
        t = pr["TIRE_WHEEL"]
        t["sold"], t["removed"], t["late"] = True, False, False
        d = fresh("TIRE_WHEEL")
        d["sold"], d["dup"] = True, True
        d["provider"] = "TreadSafe" if c["variant"] == "same_provider" else "RimShield"
        pl["extra_products"].append(d)
    elif key == "warranty_overlap":
        v = pr["VSC"]
        v["sold"], v["removed"], v["late"] = True, False, False
        v["vsc_overlap"] = int(rng.integers(24, min(36, wr, v["term_months"]) + 1))
        c["overlap"] = v["vsc_overlap"]
    elif key == "gap_no_benefit":
        g = pr["GAP"]
        g["sold"], g["removed"], g["late"] = True, False, False
        ok = False
        for attempt in range(40):
            u = float(rng.uniform(0.60, 0.78)) - 0.004 * attempt
            ptot = sum((p["price"] for p in in_contract(pl)), D(0))
            fees = pl["doc_fee"] + pl["dmv"]
            tax = money(price * pl["tax_rate"] / D(100))
            due = money(price + fees + tax + ptot - ((pl["trade_acv"] or D(0)) - (pl["trade_payoff"] or D(0))))
            a_t = D(round(u * float(pl["book"])))
            down = D(int(round(float(due - a_t) / 50) * 50))
            if down < 0 or down > price * D("0.9"):
                continue
            pl["down"] = down
            x = dm_math(pl)
            ltv = float(x["A"] / pl["book"])
            payout = calc.gap_max_payout(x["A"], pl["apr"], pl["term"], pl["book"], pl["d1"], pl["dl"], A["gap_cap_ltv"])
            if 0.60 <= ltv <= 0.80 and payout == 0:
                g["gap_payout"] = payout
                c["ltv"] = round(ltv, 4)
                ok = True
                break
        if not ok:
            raise RuntimeError(f"could not plant gap_no_benefit on deal {pl['idx']}")
    elif key == "missing_disclosure":
        pl["flags"]["disclosure"] = c["variant"]
    elif key == "price_outlier":
        cands = [k for k in ("VSC", "GAP", "PAINT_FABRIC") if k in pr and pr[k]["sold"] and not pr[k]["removed"]]
        if not cands:
            cands = ["VSC"] if rng.random() < 0.5 else ["PAINT_FABRIC"]
            pr[cands[0]]["sold"], pr[cands[0]]["removed"] = True, False
        code = str(rng.choice(cands))
        cat = cats[code]
        mult = float(rng.uniform(1.6, 2.5))
        p = pr[code]
        p["price"] = D(int(round(mid_price(cat) * mult)))
        p["cost"] = money(p["price"] * D(float(rng.uniform(cat["cost_ratio_min"], cat["cost_ratio_max"]))))
        c.update(code=code, median=mid_price(cat), mult=round(mult, 3))
        c["variant"] = code
    elif key == "hn_added_removed":
        sold = [k for k in pr if k != "GAP" and pr[k]["sold"]]
        code = str(rng.choice(sold if sold else [k for k in pr if k not in ("GAP", "VSC")]))
        pr[code]["sold"], pr[code]["removed"] = False, True
        pr[code]["consent_method"] = "e_signature"
        c["code"] = code
    elif key == "hn_apr_lowered":
        pl["post"]["rate_down"] = min(pl["markup"], float(rng.choice([0.25, 0.5, 0.75, 1.0])))
    elif key == "hn_customer_restructure":
        shorter = [t for t in (36, 48, 60, 72) if t < pl["term"]]
        if shorter and rng.random() < 0.5:
            pl["post"]["term_to"] = int(rng.choice(shorter))
        else:
            pl["post"]["down_up"] = D(int(round(rng.uniform(500, 3000) / 50) * 50))
    elif key == "hn_dmv_fee_lowered":
        pl["dmv_initial"] = pl["dmv"] + D(int(rng.integers(20, 151)))
    elif key == "noise_no_book":
        pl["book"] = None
    elif key == "noise_data_entry":
        pl["flags"]["data_entry"] = float(rng.integers(1, 5)) * 0.25
    # hn_gap_high_ltv / hn_vsc_expired are natural conditions: nothing to change
    fix_min_financed(pl)


# ---------------------------------------------------------------- rendering: events, deal row, product rows (pass 3)
def render(pl, cfg, seed, batch_id):
    rng = rs(seed, pl["idx"], 2)
    A = cfg["A"]
    cats = {r["product_code"]: r for r in cfg["products"].to_dict("records")}
    dn = pl["deal_number"]
    C = {c["key"]: c for c in pl["constructs"]}
    fm, sp = pl["fm_ref"], pl["sp_ref"]
    rate = pl["tax_rate"]
    financed = pl["financed"]
    ev, t = [], pl["created"]

    dealer_ids = cfg.get("dealer_ids", {})
    live_ids = []  # products currently on the deal, in the order they were added

    def add(typ, actor_type, actor_id, payload, lo=1.0, hi=5.0, at=None):
        nonlocal t
        t = at if at is not None else t + timedelta(minutes=float(rng.uniform(lo, hi)))
        seq = len(ev) + 1
        # Every event reaches DealTrace through the DMS, so the envelope actor_type is "dms" (spec 5.2);
        # actor_id keeps who acted (salesperson, F&I manager, CUSTOMER, lender, SYSTEM).
        ev.append(dict(deal_number=dn, seq=seq, event_type=typ, occurred_at=t, actor_type="dms", actor_id=actor_id,
                       source="dms_simulator", idempotency_key=f"{dn}-{seq:03d}", payload=jp(payload)))
        return seq

    def mk(key, seq, typ, **extra):
        if key in C:
            C[key]["marker"] = (seq, typ)
            C[key].update(extra)

    def chg(a, b, reason, kind=None):
        conv = R if kind == "rate" else (lambda v: v)
        return {"from": conv(a), "to": conv(b), "reason_code": reason}

    def product_body(code, p, product_id):
        cov = p.get("coverage")
        if cov is None and "fuel_type" in pl:
            from .extras import default_coverage
            cov = default_coverage(code, pl, 1.0, 0.0)  # duplicate products: the clean, deterministic coverage
        if code == "VSC" and p.get("vsc_overlap") is not None:
            # The answer key's overlap, made visible in the data: coverage begins so that exactly vsc_overlap months
            # of it fall inside the remaining manufacturer warranty.
            cov = {**(cov or {}), "starts_after_months": max(0, int(pl["wr_months"]) - int(p["vsc_overlap"]))}
        cov = {k: v for k, v in (cov or {}).items() if v is not None} or None
        return dict(product_id=product_id, product_type=PTYPE[code], provider=p["provider"], price=p["price"],
                    dealer_cost=p.get("cost"), term_months=p["term_months"], term_miles=p["term_miles"], coverage=cov,
                    consent=None)

    def mark(at, seq, typ, code=None):
        """Markers for extras.py constructs: the event that shows the planted issue or hard negative."""
        for c in pl["constructs"]:
            if c.get("marker_at") == at and "marker" not in c and (code is None or c.get("product_code") == code):
                c["marker"] = (seq, typ)

    def stamp_consent(method):
        """Consent is captured at the moment of adding (SYNTHETIC_DATA_SPEC 5, step 12)."""
        if method:
            ev[-1]["payload"]["consent"] = {"method": method, "captured_at": iso(t)}

    # 1-4 setup
    add("DEAL_CREATED", "user", sp, dict(dealer_id=dealer_ids.get(pl["dealer_code"], pl["dealer_code"]), deal_number=dn,
                                         channel=pl["channel"], salesperson_ref=sp), at=pl["created"])
    add("CUSTOMER_ATTACHED", "user", sp, dict(customer_initials=initials3(pl["initials"]), state_code=pl["cust_state"]), 2, 10)
    vp = dict(vin=pl["vin"], year=pl["model_year"], make=pl["make"], model=pl["model"], trim=pl["trim"], condition=pl["condition"],
              odometer=pl["odometer"], gvwr_lbs=pl["gvwr"], msrp=pl["msrp"], book_value=pl["book"],
              manufacturer_warranty=dict(months=pl["wr_months"], miles=pl["wr_miles"], in_service_date=None))
    if "fuel_type" in pl:
        vp.update(fuel_type=pl["fuel_type"], has_catalytic_converter=pl["has_catalytic_converter"], history=pl["history"])
    s = add("VEHICLE_SELECTED", "user", sp, vp, 10, 60)
    mk("noise_no_book", s, "VEHICLE_SELECTED")
    if pl["trade_acv"] is not None:
        add("TRADE_IN_ADDED", "user", sp, dict(acv=pl["trade_acv"], payoff=pl["trade_payoff"]), 5, 20)
    # 5 quotes (doc and DMV fees are inside the quoted total)
    fees_q = pl["doc_fee"] + pl["dmv_initial"]
    quote_fees = [dict(code="doc_fee", amount=pl["doc_fee"]), dict(code="dmv_fees", amount=pl["dmv_initial"])]
    for j, q in enumerate(pl["quotes"], 1):
        tax_q = money(D(q) * rate / D(100))
        add("PRICE_QUOTED", "user", sp, dict(vehicle_price=D(q), fees=quote_fees, total_price=D(q) + fees_q + tax_q,
                                             sales_tax_rate=R(rate)), 5, 30)
    s_price = add("PRICE_ACCEPTED", "customer", "CUSTOMER", dict(vehicle_price=pl["price"], fees=quote_fees,
                  total_price=pl["price"] + fees_q + money(pl["price"] * rate / D(100)), acceptance_method="signed_worksheet",
                  sales_tax_rate=R(rate)), 1, 6)
    price_accepted_at = t
    # fee events after price acceptance
    if "hn_dmv_fee_lowered" in C:
        s = add("FEE_CHANGED", "user", fm, dict(fee_code="dmv_fees", **chg(pl["dmv_initial"], pl["dmv"], "correction")), 2, 10)
        mk("hn_dmv_fee_lowered", s, "FEE_CHANGED")
    if pl["extra_fees"]:
        first = None
        for name, amt in pl["extra_fees"]:
            s = add("FEE_ADDED", "user", fm, dict(fee_code=name, amount=amt, reason_code=None), 2, 10)
            first = first or s
        mk("fee_after_acceptance", first, "FEE_ADDED", amount=sum((a for _, a in pl["extra_fees"]), D(0)))
    # 7-10 financing
    amt_xtra = sum((f[1] for f in pl["extra_fees"]), D(0))
    fees_now = pl["doc_fee"] + pl["dmv"] + amt_xtra
    tax_f = money(pl["price"] * rate / D(100))
    acv, pay = pl["trade_acv"] or D(0), pl["trade_payoff"] or D(0)
    q_pay = None
    if financed:
        term_prop = pl["term_prop"] or (pl["restructure"]["prop"] if pl["restructure"] and pl["restructure"]["kind"] == "term" else pl["term"])
        down_prop = D(pl["restructure"]["prop"]) if pl["restructure"] and pl["restructure"]["kind"] == "down" else pl["down"]
        a0 = calc.amount_financed(pl["price"], fees_now, tax_f, 0, down_prop, acv, pay)
        l0 = calc.loan(a0, pl["buy_rate"], term_prop)
        q_pay = l0["monthly_payment"]
        first_lender = pl["lender_path"][0][0] if pl["lender_path"] else pl["lender"]
        add("FINANCE_TERMS_PROPOSED", "user", fm, dict(apr=R(pl["buy_rate"]), term_months=term_prop, down_payment=down_prop,
                                                       lender_ref=first_lender), 10, 40)
        for lref, dec in pl["lender_path"]:
            add("CREDIT_APP_SUBMITTED", "user", fm, dict(lender_refs=[lref]), 2, 10)
            add("LENDER_DECISION", "lender", lref, dict(lender_ref=lref, decision=dec,
                                                        buy_rate=(R(pl["buy_rate"]) if dec != "declined" else None),
                                                        max_amount=None, max_term=None,
                                                        conditions=(["proof_of_income"] if dec == "conditional" else [])), 5, 45)
        cur_apr = pl["buy_rate"]
        if pl["markup"] > 0:
            n_apr = round(pl["buy_rate"] + pl["markup"], 3)
            add("RATE_CHANGED", "user", fm, chg(cur_apr, n_apr, "dealer_participation", "rate"), 1, 5)
            cur_apr = n_apr
        if "missing_reason" in C:
            s = add("RATE_CHANGED", "user", fm, chg(cur_apr, pl["apr"], None, "rate"), 1, 5)
            mk("missing_reason", s, "RATE_CHANGED")
            cur_apr = pl["apr"]
        if "noise_data_entry" in C:
            d = pl["flags"]["data_entry"]
            s = add("RATE_CHANGED", "user", fm, chg(cur_apr, round(cur_apr + d, 3), "data_entry_correction", "rate"), 1, 3)
            mk("noise_data_entry", s, "RATE_CHANGED")
            add("RATE_CHANGED", "user", fm, chg(round(cur_apr + d, 3), cur_apr, "data_entry_correction", "rate"),
                at=t + timedelta(seconds=int(rng.integers(20, 110))))
    # 11-12 products
    menu = [p for k, p in pl["prods"].items()]
    s_menu = add("PRODUCT_MENU_PRESENTED", "user", fm, dict(options=[dict(product_type=PTYPE[p["code"]], price=p["price"],
                                                                 term_months=p["term_months"]) for p in menu],
                                                   payment_options=[],
                                                   compares_lower_payment=bool(pl.get("compares_lower_payment"))), 2, 8)
    mark("menu", s_menu, "PRODUCT_MENU_PRESENTED")
    pid = lambda k: f"P-{100000 + pl['idx'] * 10 + k}"
    pids = {code: pid(n) for n, code in enumerate(PCODES)}
    ev_added, ev_removed = {}, {}
    ptot = D(0)
    for code in PCODES:
        if code not in pl["prods"]:
            continue
        p = pl["prods"][code]
        if (p["sold"] or p["removed"]) and not p["late"]:
            ptot += p["price"]
            s = add("PRODUCT_ADDED", "user", fm, product_body(code, p, pids[code]), 1, 4)
            stamp_consent(p["consent_method"])
            live_ids.append(pids[code])
            ev_added[code] = (s, t)
            if not p["removed"]:
                mark("product", s, "PRODUCT_ADDED", code)
            if p["removed"]:
                ptot -= p["price"]
                add("PRODUCT_REMOVED", "customer", "CUSTOMER", dict(product_id=pids[code], reason_code="customer_request"), 2, 9)
                live_ids.remove(pids[code])
                ev_removed[code] = t
                if C.get("hn_added_removed", {}).get("code") == code:
                    mk("hn_added_removed", s, "PRODUCT_ADDED")
            if C.get("late_add_on", {}).get("variant") == "no_consent" and C["late_add_on"].get("code") == code:
                mk("late_add_on", s, "PRODUCT_ADDED", price=p["price"])
            if "warranty_overlap" in C and code == "VSC":
                mk("warranty_overlap", s, "PRODUCT_ADDED", price=p["price"], term=p["term_months"])
            if "gap_no_benefit" in C and code == "GAP":
                mk("gap_no_benefit", s, "PRODUCT_ADDED", price=p["price"])
            if "price_outlier" in C and C["price_outlier"].get("code") == code:
                mk("price_outlier", s, "PRODUCT_ADDED", price=p["price"])
            if "hn_gap_high_ltv" in C and code == "GAP":
                mk("hn_gap_high_ltv", s, "PRODUCT_ADDED")
            if "hn_vsc_expired" in C and code == "VSC":
                mk("hn_vsc_expired", s, "PRODUCT_ADDED")
        else:
            add("PRODUCT_DECLINED", "customer", "CUSTOMER", dict(product_type=PTYPE[code]), 1, 4)
    for n, p in enumerate(pl["extra_products"]):
        ptot += p["price"]
        s = add("PRODUCT_ADDED", "user", fm, product_body(p["code"], p, pid(6 + n)), 1, 4)
        stamp_consent(p["consent_method"] or "e_signature")
        live_ids.append(pid(6 + n))
        ev_added[f"{p['code']}#dup"] = (s, t)
        mk("duplicate_coverage", s, "PRODUCT_ADDED", price=p["price"])
    # masking term change
    if "payment_masking" in C:
        s = add("TERM_CHANGED", "user", fm, chg(pl["term_prop"], pl["term"], None), 3, 10)
        mk("payment_masking", s, "TERM_CHANGED")
    # 13 customer restructure
    rs_ = pl["restructure"]
    if rs_ and financed:
        if rs_["kind"] == "term":
            add("TERM_CHANGED", "customer", "CUSTOMER", chg(term_prop, pl["term"], "customer_request"), 2, 8)
        else:
            add("DOWN_PAYMENT_CHANGED", "customer", "CUSTOMER", chg(down_prop, pl["down"], "customer_request"), 2, 8)
    # 14-15 disclosure + acceptance
    acc = dm_math(pl, accept_stage=True)
    # Required disclosures (gold cards): itemised total price, add-ons are optional, total of payments when
    # financed, and the lower-payment warning when the menu compares a lower payment. Planted cases omit one.
    omit = pl.get("disclosure_omit", set())
    required = ["total_price", "addon_not_required"] + (["total_of_payments"] if financed else []) + (
        ["lower_payment_warning"] if pl.get("compares_lower_payment") else [])
    first_disc = True
    for dt in required:
        if dt in omit:
            continue
        s = add("DISCLOSURE_PRESENTED", "user", fm, dict(disclosure_type=dt, version="v1", acknowledged=True),
                2 if first_disc else 0.2, 8 if first_disc else 1.0)
        first_disc = False
        if dt == "lower_payment_warning":
            mark("warning", s, "DISCLOSURE_PRESENTED")
    ta = dict(total_price=acc["total_due"], product_ids=list(live_ids), apr=None, term_months=None, monthly_payment=None,
              acceptance_method="e_signature")
    if financed:
        ta.update(apr=R(pl["apr"]), term_months=pl["term"], monthly_payment=acc["monthly_payment"])
    s_terms = add("TERMS_ACCEPTED", "customer", "CUSTOMER", ta, 2, 10)
    terms_accepted_at = t
    # post-acceptance events (times are spread over the 5-20 minute signing window)
    post = []
    apr_c, term_c, down_c = pl["apr"], pl["term"], pl["down"]
    late = [(code, p) for code, p in pl["prods"].items() if p["late"] and p["sold"]]
    for code, p in late:
        post.append(("PRODUCT_ADDED", "user", fm, product_body(code, p, pids[code]), ("late_add_on", code), p["consent_method"]))
    if "rate_up" in pl["post"]:
        n = round(apr_c + pl["post"]["rate_up"], 3)
        post.append(("RATE_CHANGED", "user", fm, chg(apr_c, n, None, "rate"), ("rate_after_approval", None), None))
        apr_c = n
    if "rate_down" in pl["post"]:
        n = round(apr_c - pl["post"]["rate_down"], 3)
        post.append(("RATE_CHANGED", "user", fm, chg(apr_c, n, "better_rate_qualified", "rate"), ("hn_apr_lowered", None), None))
        apr_c = n
    if "term_to" in pl["post"]:
        post.append(("TERM_CHANGED", "customer", "CUSTOMER", chg(term_c, pl["post"]["term_to"], "customer_request"),
                     ("hn_customer_restructure", None), None))
        term_c = pl["post"]["term_to"]
    if "down_up" in pl["post"]:
        post.append(("DOWN_PAYMENT_CHANGED", "customer", "CUSTOMER", chg(down_c, down_c + pl["post"]["down_up"], "customer_request"),
                     ("hn_customer_restructure", None), None))
        down_c = down_c + pl["post"]["down_up"]
    final = dm_math(pl, apr=apr_c, term=term_c, down=down_c) if financed else dm_math(pl)
    docs = [("buyers_order", None), ("retail_installment_contract" if financed else "cash_bill_of_sale", None)]
    if pl.get("cancel_notice"):
        docs.append(("three_day_cancel_notice", None))  # CARS Act notice for used vehicles at or below $50,000
    for p in in_contract(pl):
        docs.append(("product_contract", p["code"]))
    for dtype, pc in docs:
        doc_type = dtype if pc is None else f"{PTYPE[pc].lower()}_contract"
        post.append(("DOCUMENT_ATTACHED", "system", "SYSTEM", dict(doc_type=doc_type, signed=True,
                     doc_sha256=hashlib.sha256(f"{dn}|{dtype}|{pc}|{seed}".encode()).hexdigest()), None, None))
    W = float(rng.uniform(5, 20))
    offs = sorted(float(x) for x in rng.uniform(0.3, W - 0.3, len(post)))
    for off, (typ, at_, aid, payload, tag, consent_method) in zip(offs, post):
        s = add(typ, at_, aid, payload, at=terms_accepted_at + timedelta(minutes=off))
        if typ == "PRODUCT_ADDED":
            stamp_consent(consent_method)
            live_ids.append(payload["product_id"])
            mark("product", s, "PRODUCT_ADDED", tag[1] if tag else None)
        if tag and tag[0] in C:
            key, code = tag
            if key == "late_add_on":
                if C[key].get("code") == code and C[key]["variant"] == "after_terms":
                    mk(key, s, "PRODUCT_ADDED", price=pl["prods"][code]["price"])
                    ev_added[code] = (s, t)
            else:
                mk(key, s, typ)
    signing_at = terms_accepted_at + timedelta(minutes=W)
    final_terms = None
    if financed:
        final_terms = dict(apr=R(apr_c), term_months=term_c, amount_financed=final["A"], monthly_payment=final["monthly_payment"],
                           products=list(live_ids))
    s_sign = add("CONTRACT_SIGNED", "customer", "CUSTOMER", dict(contract_date=signing_at.astimezone(PT).date().isoformat(),
                                                                 final_terms=final_terms), at=signing_at)
    signed_at = t
    if "missing_disclosure" in C and "marker" not in C["missing_disclosure"]:
        mk("missing_disclosure", s_sign, "CONTRACT_SIGNED")
    mark("contract", s_sign, "CONTRACT_SIGNED")
    status = "contracted"
    eligible = pl["condition"] == "used" and pl["price"] <= 50000 and pl["deal_date"] >= CARS_DATE
    if (eligible and rng.random() < A["cancel_share_eligible"]):
        add("CANCELLATION_REQUESTED", "customer", "CUSTOMER", dict(channel="in_person", within_window=True),
            at=signed_at + timedelta(days=float(rng.uniform(0.3, 2.8))))
        status = "cancelled_3day_right"
    if rng.random() < A["unwind_share"]:
        add("DEAL_UNWOUND", "user", fm, dict(reason_code="financing_failed"), at=t + timedelta(days=float(rng.uniform(3, 20))))
        status = "unwound"
    # ---- results
    # fees_total / down for cash
    down_final = final["down"] if financed else final["total_due"]
    reserve = D(0)
    if financed:
        a = final["A"]
        reserve = money(D(A["reserve_share"]) * (calc.loan(a, apr_c, term_c)["finance_charge"] - calc.loan(a, pl["buy_rate"], term_c)["finance_charge"]))
        reserve = max(reserve, D(0))
    gross = sum((p["price"] - p["cost"] for p in in_contract(pl)), D(0)) + reserve
    ltv = None
    if financed and pl["book"]:
        ltv = (final["A"] / pl["book"]).quantize(D("0.0001"))
    deal = dict(batch_id=batch_id, deal_number=dn, dealer_code=pl["dealer_code"], channel=pl["channel"], salesperson_ref=sp, fi_manager_ref=fm,
                deal_created_at=iso(pl["created"]), customer_initials=pl["initials"], customer_state=pl["cust_state"],
                credit_score=pl["credit_score"], credit_tier=pl["tier"], condition=pl["condition"], model_code=pl["model_code"],
                model_year=pl["model_year"], vin=pl["vin"], odometer=pl["odometer"], msrp=pl["msrp"], book_value=pl["book"],
                gvwr_lbs=pl["gvwr"], warranty_basic_remaining_months=pl["wr_months"], warranty_basic_remaining_miles=pl["wr_miles"],
                transaction_type="retail_installment" if financed else "cash", vehicle_price=final["price"], doc_fee=pl["doc_fee"],
                dmv_fees=pl["dmv"], fees_total=final["fees"], sales_tax=final["tax"], trade_acv=pl["trade_acv"], trade_payoff=pl["trade_payoff"],
                down_payment=down_final, products_total=final["ptot"], amount_financed=final["A"], lender_ref=pl["lender"],
                buy_rate=pl["buy_rate"], dealer_markup_pts=pl["markup"], apr=apr_c if financed else None, term_months=term_c if financed else None,
                monthly_payment=final.get("monthly_payment") if financed else None, total_of_payments=final.get("total_of_payments") if financed else None,
                finance_charge=final.get("finance_charge") if financed else None, ltv=ltv, price_accepted_at=iso(price_accepted_at),
                terms_accepted_at=iso(terms_accepted_at), contract_signed_at=iso(signed_at), quoted_payment_at_price_acceptance=q_pay,
                fi_gross=money(gross) if status != "unwound" else D(0), status=status, event_count=len(ev))
    # products
    prows = []
    for n, code in enumerate(PCODES):
        if code not in pl["prods"]:
            continue
        p = pl["prods"][code]
        cat = cats[code]
        added = ev_added.get(code)
        prows.append(_prow(dn, pids[code], cat, p, added, ev_removed.get(code), terms_accepted_at, pl))
    for n, p in enumerate(pl["extra_products"]):
        cat = cats[p["code"]]
        prows.append(_prow(dn, pid(6 + n), cat, p, ev_added.get(f"{p['code']}#dup"), None, terms_accepted_at, pl))
    # exposure for labels
    _exposures(pl, C, final, l0 if financed else None, q_pay)
    return deal, prows, ev, dict(final=final, apr=apr_c, term=term_c)


def _prow(dn, pid_, cat, p, added, removed_at, terms_at, pl):
    sold = bool(p["sold"] and not p["removed"])
    return dict(deal_number=dn, product_id=pid_, product_code=p["code"], product_type=cat["product_type"], provider=p["provider"], offered=True,
                sold=sold, price=p["price"], dealer_cost=p["cost"], term_months=p["term_months"], term_miles=p["term_miles"],
                added_at=iso(added[1]) if added else None, added_seq=added[0] if added else None,
                added_after_terms_accepted=bool(added and added[1] > terms_at), consent_method=p["consent_method"] if added else None,
                consent_captured_at=iso(added[1]) if (added and p["consent_method"]) else None,
                removed_at=iso(removed_at) if removed_at else None,
                vsc_overlap_months=(p["vsc_overlap"] if p["code"] == "VSC" else None),
                gap_max_expected_payout=(p["gap_payout"] if p["code"] == "GAP" else None))


def _exposures(pl, C, final, l0, q_pay):
    for key, c in C.items():
        base = key
        if base == "late_add_on":
            c["exposure"] = c.get("price", D(0))
        elif base == "fee_after_acceptance":
            c["exposure"] = c.get("amount", D(0))
        elif base == "payment_masking":
            ext = calc.loan(final["A"], pl["apr"], pl["term_prop"])["total_of_payments"]
            c["exposure"] = max(D(0), final["total_of_payments"] - ext)
        elif base in ("rate_after_approval", "missing_reason"):
            c["exposure"] = D(0)  # filled by caller with extra interest where relevant
            if financed_ok(pl) and base == "rate_after_approval":
                d = D(pl["post"]["rate_up"])
                a = final["A"]
                c["exposure"] = max(D(0), calc.loan(a, pl["apr"] + float(d), final.get("term", pl["term"]))["total_of_payments"] - calc.loan(a, pl["apr"], pl["term"])["total_of_payments"]) if False else money(abs(calc.loan(a, pl["apr"] + float(d), pl["term"])["total_of_payments"] - calc.loan(a, pl["apr"], pl["term"])["total_of_payments"]))
            if base == "missing_reason" and financed_ok(pl) and pl["mr_delta"] > 0:
                a = final["A"]
                c["exposure"] = money(calc.loan(a, pl["apr"], pl["term"])["total_of_payments"] - calc.loan(a, pl["apr"] - pl["mr_delta"], pl["term"])["total_of_payments"])
        elif base == "duplicate_coverage":
            c["exposure"] = c.get("price", D(0))
        elif base == "warranty_overlap":
            c["exposure"] = money(c.get("price", D(0)) * D(c.get("overlap", 0)) / D(max(c.get("term", 1), 1)))
        elif base == "gap_no_benefit":
            c["exposure"] = c.get("price", D(0))
        elif base == "missing_disclosure":
            # Exposure follows the card: products_total for the add-on disclosure, finance_charge for the financing ones.
            if c.get("variant") in ("total_of_payments", "lower_payment_warning") and final.get("finance_charge") is not None:
                c["exposure"] = final["finance_charge"]
            else:
                c["exposure"] = final["ptot"]
        elif base == "price_outlier":
            c["exposure"] = max(D(0), c.get("price", D(0)) - D(int(c.get("median", 0))))
        elif "exposure" not in c:  # extras.py sets exposure for the gold-card issues itself
            c["exposure"] = D(0)


def financed_ok(pl):
    return pl["financed"]
