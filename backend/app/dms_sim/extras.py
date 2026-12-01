"""Gold-card data (gold rule cards README, "Data the dataset must add") and the six new planted issues.

Every attribute here comes from its own random stream, so the deals, products and planted issues of the original
generator are unchanged. Clean deals never trip a gold card by accident: EV maintenance plans have no oil changes,
EV theft products have no catalytic-converter marking, nitrogen purity is at least 95%, paint protection never
voids the paint warranty, a service contract on a vehicle with a recorded condition covers preexisting conditions,
and every deal carries the disclosures and notices it needs.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.dms_sim import generator as _gen


def rs(*keys: int) -> Any:
    """numpy Generator for (seed, keys...) from the ported, untyped generator."""
    return _gen.rs(*keys)  # type: ignore[no-untyped-call]


Plan = dict[str, Any]

# Experian Q2 2026 share of new-vehicle financing; used shares are assumptions.
FUEL_NEW = (("ev", 0.0815), ("hybrid", 0.168))
FUEL_USED = (("ev", 0.04), ("hybrid", 0.08))
HISTORY_USED = (("prior_crash", 0.06), ("prior_flood", 0.01), ("prior_mechanical_issue", 0.04))  # assumptions
CANCEL_NOTICE_MAX_PRICE = Decimal("50000")

PLANT = {  # issue -> (share, of what)
    "ev_oil_change": (0.15, "EV deals that buy maintenance"),
    "cat_marking_no_converter": (0.10, "EV deals that buy a theft product"),
    "nitrogen_low_purity": (0.005, "all deals"),
    "paint_voids_warranty": (0.003, "all deals"),
    "vsc_void_preexisting": (0.20, "used deals with a history flag that buy a VSC"),
    "cancel_notice_missing": (0.03, "used deals at or below $50,000"),
}
EXTRA_ISSUES = tuple(PLANT)
# Hard negative key -> (issue it tests, variant)
EXTRA_HN = {
    "hn_ev_maint_no_oil": ("ev_oil_change", "ev_maintenance_without_oil_changes"),
    "hn_ev_theft_vin_only": ("cat_marking_no_converter", "ev_theft_vin_etching_only"),
    "hn_nitrogen_high_purity": ("nitrogen_low_purity", "nitrogen_95_to_99_pct"),
    "hn_paint_safe": ("paint_voids_warranty", "paint_protection_keeps_warranty"),
    "hn_history_vsc_covers": ("vsc_void_preexisting", "flagged_history_vsc_covers_preexisting"),
    "hn_used_over_limit": ("cancel_notice_missing", "used_over_50000_no_notice"),
    "hn_lower_payment_warned": ("missing_disclosure", "lower_payment_compared_with_warning"),
}
PRODUCT_OF = {
    "ev_oil_change": "PREPAID_MAINT", "cat_marking_no_converter": "THEFT_ETCH", "nitrogen_low_purity": "TIRE_WHEEL",
    "paint_voids_warranty": "PAINT_FABRIC", "vsc_void_preexisting": "VSC",
    "hn_ev_maint_no_oil": "PREPAID_MAINT", "hn_ev_theft_vin_only": "THEFT_ETCH", "hn_nitrogen_high_purity": "TIRE_WHEEL",
    "hn_paint_safe": "PAINT_FABRIC", "hn_history_vsc_covers": "VSC",
}  # fmt: skip
DISCLOSURE_VARIANTS = ("addon_not_required", "total_of_payments", "lower_payment_warning")


def _pct(x: float) -> Decimal:
    return Decimal(str(round(x, 1)))


def default_coverage(code: str, pl: Plan, u: float, v: float) -> dict[str, Any] | None:
    """Clean coverage for one product. u and v are uniform draws from the deal's extras stream."""
    fuel = pl.get("fuel_type", "gas")
    if code == "VSC":
        flagged = any((pl.get("history") or {}).values())
        return {"excludes_preexisting": False if flagged else u < 0.5}
    if code == "PREPAID_MAINT":
        return {"oil_changes": fuel != "ev"}
    if code == "THEFT_ETCH":
        return {
            "vin_etching": True,
            "catalytic_converter_marking": bool(pl.get("has_catalytic_converter")) and u < 0.4,
        }
    if code == "TIRE_WHEEL":
        fill = u < 0.3
        return {"nitrogen_fill": fill, "nitrogen_purity_pct": _pct(95 + 4.9 * v) if fill else None}
    if code == "PAINT_FABRIC":
        return {"voids_paint_warranty": False}
    return None  # GAP: max benefit comes from the lender cap, not stored here


def enrich(pl: Plan, seed: int) -> None:
    rng = rs(seed, pl["idx"], 61)
    new = pl["condition"] == "new"
    u = float(rng.random())
    if pl.get("segment") == "hd_pickup":
        fuel = "diesel" if u < 0.7 else "gas"
    else:
        shares = FUEL_NEW if new else FUEL_USED
        fuel, acc = "gas", 0.0
        for name, share in shares:
            acc += share
            if u < acc:
                fuel = name
                break
    pl["fuel_type"] = fuel
    pl["has_catalytic_converter"] = fuel != "ev"
    pl["history"] = None if new else {k: bool(rng.random() < p) for k, p in HISTORY_USED}
    for code, p in pl["prods"].items():
        p["coverage"] = default_coverage(code, pl, float(rng.random()), float(rng.random()))
    pl["needs_cancel_notice"] = (not new) and Decimal(pl["price"]) <= CANCEL_NOTICE_MAX_PRICE
    pl["cancel_notice"] = pl["needs_cancel_notice"]
    pl["compares_lower_payment"] = False
    pl["disclosure_omit"] = set()


def _sold(pl: Plan, code: str) -> bool:
    p = pl["prods"].get(code)
    return bool(p and p["sold"] and not p["removed"])


def _choose(rng: Any, cands: list[Plan], k: int) -> list[Plan]:
    if not cands or k <= 0:
        return []
    idx = rng.choice(len(cands), size=min(k, len(cands)), replace=False)
    return [cands[int(i)] for i in sorted(idx)]


def _construct(pl: Plan, key: str, kind: str, variant: str, **extra: Any) -> None:
    pl["constructs"].append(dict(key=key, kind=kind, variant=variant, **extra))


def validate_extras(deals: Any, events: Any, labels: Any) -> list[dict[str, Any]]:
    """Self-test rows for the gold-card data (same shape as validate.py rows)."""
    import json

    def row(name: str, actual: Any, target: str, ok: bool, note: str = "") -> dict[str, Any]:
        return dict(check=name, target=target, actual=actual, status="PASS" if ok else "FAIL", note=note)

    rows: list[dict[str, Any]] = []
    planted = {
        (r.deal_number, r.issue_type, r.variant) for r in labels[labels.kind == "planted"].itertuples()
    }
    # Heavy-duty hard negatives carry an issue on purpose (out of scope); they also excuse a missing disclosure.
    labelled = {(r.deal_number, r.issue_type, r.variant) for r in labels.itertuples()}

    def has(dn: str, issue: str) -> bool:
        return any(p[0] == dn and p[1] == issue for p in planted)

    def has_any(dn: str, issue: str) -> bool:
        return any(p[0] == dn and p[1] == issue for p in labelled)

    vehicle: dict[str, dict[str, Any]] = {}
    menu_cmp: dict[str, bool] = {}
    discl: dict[str, set[str]] = {}
    docs: dict[str, set[str]] = {}
    products: dict[str, list[dict[str, Any]]] = {}
    for e in events.itertuples():
        p = json.loads(e.payload_json)
        if e.event_type == "VEHICLE_SELECTED":
            vehicle[e.deal_number] = p
        elif e.event_type == "PRODUCT_MENU_PRESENTED":
            menu_cmp[e.deal_number] = bool(p.get("compares_lower_payment"))
        elif e.event_type == "DISCLOSURE_PRESENTED":
            discl.setdefault(e.deal_number, set()).add(p["disclosure_type"])
        elif e.event_type == "DOCUMENT_ATTACHED":
            docs.setdefault(e.deal_number, set()).add(p["doc_type"])
        elif e.event_type == "PRODUCT_ADDED":
            products.setdefault(e.deal_number, []).append(p)
    gen = deals[deals.deal_number != "DT-10482"]
    fuel = {dn: v.get("fuel_type") for dn, v in vehicle.items()}
    for cond, targets in (("new", FUEL_NEW), ("used", FUEL_USED)):
        dns = [dn for dn in gen[gen.condition == cond].deal_number if dn in fuel]
        for f, share in targets:
            actual = sum(int(fuel[dn] == f) for dn in dns) / max(len(dns), 1)
            tol = 0.04 if f == "hybrid" else 0.03
            rows.append(
                row(
                    f"assumption: {cond} {f} share",
                    f"{actual:.4f}",
                    f"{share} +/- {tol}",
                    abs(actual - share) <= tol,
                    "Experian Q2 2026" if cond == "new" else "assumption",
                )
            )
    cat_ok = all(
        (v.get("has_catalytic_converter") is False) == (v.get("fuel_type") == "ev") for v in vehicle.values()
    )
    rows.append(row("catalytic converter absent only on EVs", str(cat_ok), "True", cat_ok))
    hist_ok = all((v.get("history") is None) == (v.get("condition") == "new") for v in vehicle.values())
    rows.append(row("vehicle history on used vehicles only", str(hist_ok), "True", hist_ok))
    fin = set(deals[deals.transaction_type != "cash"].deal_number)
    missing = 0
    for dn in gen.deal_number:
        need = {"total_price", "addon_not_required"} | ({"total_of_payments"} if dn in fin else set())
        if menu_cmp.get(dn) and not has_any(dn, "payment_masking"):
            need.add("lower_payment_warning")
        need -= {v for (d, i, v) in labelled if d == dn and i == "missing_disclosure"}
        missing += int(not need <= discl.get(dn, set()))
    rows.append(
        row("clean deals carry the required disclosures", f"{missing} deals missing one", "0", missing == 0)
    )
    eligible = gen[
        (gen.condition == "used") & (gen.vehicle_price.astype(float) <= float(CANCEL_NOTICE_MAX_PRICE))
    ].deal_number
    no_notice = sum(
        1
        for dn in eligible
        if "three_day_cancel_notice" not in docs.get(dn, set()) and not has(dn, "cancel_notice_missing")
    )
    rows.append(
        row(
            "eligible used deals carry the three-day cancel notice",
            f"{no_notice} without",
            "0",
            no_notice == 0,
        )
    )
    stray = 0
    for dn, plist in products.items():
        v = vehicle.get(dn, {})
        flagged = any((v.get("history") or {}).values())
        for p in plist:
            cov = p.get("coverage") or {}
            t = p["product_type"]
            stray += int(
                t == "MAINTENANCE"
                and v.get("fuel_type") == "ev"
                and cov.get("oil_changes") is True
                and not has(dn, "ev_oil_change")
            )
            stray += int(
                t == "THEFT"
                and v.get("fuel_type") == "ev"
                and cov.get("catalytic_converter_marking") is True
                and not has(dn, "cat_marking_no_converter")
            )
            stray += int(
                t == "TIRE_WHEEL"
                and cov.get("nitrogen_fill") is True
                and Decimal(str(cov.get("nitrogen_purity_pct", "100"))) < 95
                and not has(dn, "nitrogen_low_purity")
            )
            stray += int(
                t == "APPEARANCE"
                and cov.get("voids_paint_warranty") is True
                and not has(dn, "paint_voids_warranty")
            )
            stray += int(
                t == "VSC"
                and flagged
                and cov.get("excludes_preexisting") is True
                and not has(dn, "vsc_void_preexisting")
            )
    rows.append(row("no clean deal trips a gold card", f"{stray} unplanted hits", "0", stray == 0))
    counts = {i: sum(1 for p in planted if p[1] == i) for i in EXTRA_ISSUES}
    rows.append(
        row(
            "planted gold-card issues (informational)",
            json.dumps(counts),
            "each issue present where its pool exists",
            True,
        )
    )
    return rows


def assign_extras(plans: list[Plan], seed: int, cfg: dict[str, Any]) -> dict[str, int]:
    """Plant the six gold-card issues and their hard negatives; adapt missing_disclosure and payment_masking.
    Returns planted counts by issue for the validator."""
    for (
        pl
    ) in plans:  # apply_construct may have replaced product dicts (masking search): give them coverage too
        fill = rs(seed, pl["idx"], 62)
        for code, p in pl["prods"].items():
            if "coverage" not in p:
                p["coverage"] = default_coverage(code, pl, float(fill.random()), float(fill.random()))
    rng = rs(seed, 888888)
    n_all = len(plans)
    per_hn = max(1, round(cfg["A"]["hard_negative_each"] * n_all))
    counts: dict[str, int] = {}
    ev = [pl for pl in plans if pl["fuel_type"] == "ev"]
    pools = {
        "ev_oil_change": [pl for pl in ev if _sold(pl, "PREPAID_MAINT")],
        "cat_marking_no_converter": [pl for pl in ev if _sold(pl, "THEFT_ETCH")],
        "nitrogen_low_purity": [pl for pl in plans if _sold(pl, "TIRE_WHEEL")],
        "paint_voids_warranty": [pl for pl in plans if _sold(pl, "PAINT_FABRIC")],
        "vsc_void_preexisting": [
            pl for pl in plans if pl["history"] and any(pl["history"].values()) and _sold(pl, "VSC")
        ],
        "cancel_notice_missing": [pl for pl in plans if pl["needs_cancel_notice"]],
    }
    planted_ids: dict[str, set[int]] = {}
    for issue, (share, _) in PLANT.items():
        pool = pools[issue]
        base = n_all if issue in ("nitrogen_low_purity", "paint_voids_warranty") else len(pool)
        k = round(share * base)
        if k == 0 and pool and share >= 0.1:
            k = 1  # keep at least one example of every gold-card issue in a batch
        chosen = _choose(rng, pool, k)
        planted_ids[issue] = {pl["idx"] for pl in chosen}
        counts[issue] = len(chosen)
        for pl in chosen:
            code = PRODUCT_OF.get(issue)
            if issue == "ev_oil_change":
                pl["prods"][code]["coverage"]["oil_changes"] = True
            elif issue == "cat_marking_no_converter":
                pl["prods"][code]["coverage"]["catalytic_converter_marking"] = True
            elif issue == "nitrogen_low_purity":
                pl["prods"][code]["coverage"].update(
                    nitrogen_fill=True, nitrogen_purity_pct=_pct(85 + 9.9 * float(rng.random()))
                )
            elif issue == "paint_voids_warranty":
                pl["prods"][code]["coverage"]["voids_paint_warranty"] = True
            elif issue == "vsc_void_preexisting":
                pl["prods"][code]["coverage"]["excludes_preexisting"] = True
            elif issue == "cancel_notice_missing":
                pl["cancel_notice"] = False
            exposure = Decimal(pl["price"]) if code is None else pl["prods"][code]["price"]
            _construct(
                pl,
                issue,
                "planted",
                issue,
                product_code=code,
                exposure=exposure,
                marker_at="contract" if code is None else "product",
            )

    # Hard negatives: near misses that must not fire.
    hn_pools = {
        "hn_ev_maint_no_oil": pools["ev_oil_change"],
        "hn_ev_theft_vin_only": pools["cat_marking_no_converter"],
        "hn_nitrogen_high_purity": pools["nitrogen_low_purity"],
        "hn_paint_safe": pools["paint_voids_warranty"],
        "hn_history_vsc_covers": pools["vsc_void_preexisting"],
        "hn_used_over_limit": [pl for pl in plans if pl["condition"] == "used" and not pl["needs_cancel_notice"]],
        "hn_lower_payment_warned": [pl for pl in plans if pl["financed"]
                                    and not any(c["key"] in ("payment_masking", "missing_disclosure") for c in pl["constructs"])],
    }  # fmt: skip
    for key, pool in hn_pools.items():
        issue, variant = EXTRA_HN[key]
        free = [pl for pl in pool if pl["idx"] not in planted_ids.get(issue, set())]
        for pl in _choose(rng, free, per_hn):
            code = PRODUCT_OF.get(key)
            if key == "hn_nitrogen_high_purity":
                pl["prods"][code]["coverage"].update(
                    nitrogen_fill=True, nitrogen_purity_pct=_pct(95 + 4 * float(rng.random()))
                )
            elif key == "hn_lower_payment_warned":
                pl["compares_lower_payment"] = True
            marker_at = "product" if code else ("warning" if key == "hn_lower_payment_warned" else "contract")
            _construct(pl, key, "hard_negative", variant, product_code=code, marker_at=marker_at)

    # missing_disclosure: three variants mapped to the gold cards; cash deals can only miss the add-on disclosure.
    for pl in plans:
        for c in pl["constructs"]:
            if c["key"] == "missing_disclosure":
                if c["variant"] not in DISCLOSURE_VARIANTS or (
                    not pl["financed"] and c["variant"] != "addon_not_required"
                ):
                    c["variant"] = "addon_not_required"
                pl["disclosure_omit"].add(c["variant"])
                if c["variant"] == "lower_payment_warning":
                    pl["compares_lower_payment"] = True
                c["marker_at"] = "menu" if c["variant"] == "lower_payment_warning" else "contract"
            elif c["key"] == "payment_masking":
                # Masking compares a lower payment without the warning (CA.CARS.LOWER_PAYMENT_WARNING also fires).
                pl["compares_lower_payment"] = True
                pl["disclosure_omit"].add("lower_payment_warning")
    return counts
