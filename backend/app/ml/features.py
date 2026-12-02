"""Feature building for the pricing and reviewer-confirmation models (spec 12.3). Pure functions over a deal's events
and projected state, so training and scoring use exactly the same features."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from app.events.projector import ProjectorEvent

PRICING_FEATURES = ("price", "price_to_financed", "term_months", "vehicle_price", "condition_new")
CONFIRM_FEATURES = (
    "rule_code", "severity", "exposure", "price_percentile", "changes_after_acceptance", "minutes_accept_to_change",
    "ltv", "apr_minus_buy_rate",
)  # fmt: skip
SEVERITY = {"low": 1, "medium": 2, "high": 3, "critical": 4}
CHANGE_TYPES = {"RATE_CHANGED", "TERM_CHANGED", "DOWN_PAYMENT_CHANGED", "FEE_ADDED", "FEE_CHANGED", "PRODUCT_ADDED",
                "PRODUCT_PRICE_CHANGED", "PRODUCT_REMOVED"}  # fmt: skip


def _f(v: Any) -> float:
    try:
        return float(Decimal(str(v))) if v not in (None, "") else 0.0
    except Exception:
        return 0.0


def pricing_rows(state: dict[str, Any], computed: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per product on the deal: price, price / amount financed, term, vehicle price, new or used."""
    financed = _f(computed.get("amount_financed")) or _f(state.get("vehicle_price"))
    vehicle = state.get("vehicle") or {}
    rows = []
    for pid, p in state.get("products", {}).items():
        price = _f(p.get("price"))
        rows.append({
            "product_id": pid, "product_type": p.get("product_type"), "price": price,
            "price_to_financed": price / financed if financed else 0.0, "term_months": _f(p.get("term_months")),
            "vehicle_price": _f(state.get("vehicle_price")), "condition_new": 1.0 if vehicle.get("condition") == "new" else 0.0,
        })  # fmt: skip
    return rows


def change_timing(events: Sequence[ProjectorEvent]) -> tuple[int, float]:
    """(changes after PRICE_ACCEPTED, minutes from acceptance to the first change; -1 when none)."""
    accepted = next((e for e in events if e.event_type == "PRICE_ACCEPTED"), None)
    if accepted is None:
        return 0, -1.0
    after = [e for e in events if e.seq > accepted.seq and e.event_type in CHANGE_TYPES]
    if not after:
        return 0, -1.0
    return len(after), (after[0].occurred_at - accepted.occurred_at).total_seconds() / 60


def buy_rate(events: Sequence[ProjectorEvent]) -> float | None:
    for e in events:
        if e.event_type == "LENDER_DECISION" and e.payload.get("buy_rate") is not None:
            return _f(e.payload["buy_rate"])
    return None


def confirm_row(*, rule_key: str, rule_codes: dict[str, int], severity: str, exposure: Any, price_percentile: float,
                events: Sequence[ProjectorEvent], state: dict[str, Any], computed: dict[str, Any]) -> dict[str, float]:  # fmt: skip
    n, minutes = change_timing(events)
    apr, buy = _f(state.get("apr")), buy_rate(events)
    return {
        "rule_code": float(rule_codes.setdefault(rule_key, len(rule_codes))), "severity": float(SEVERITY.get(severity, 2)),
        "exposure": _f(exposure), "price_percentile": price_percentile, "changes_after_acceptance": float(n),
        "minutes_accept_to_change": minutes, "ltv": _f(computed.get("ltv")),
        "apr_minus_buy_rate": apr - buy if buy is not None and apr else 0.0,
    }  # fmt: skip
