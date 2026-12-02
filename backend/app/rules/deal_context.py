"""Build the rule-check context for a deal from its events (spec 9.2): states after every event, the finance
values, and the benefit simulators fed from the deal itself."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.benefit import gap as gap_sim
from app.benefit import vsc as vsc_sim
from app.benefit.depreciation import rates_for
from app.core.money import money_str
from app.events.projector import Projection, ProjectorEvent, replay
from app.rules.check_library.context import DealContext, Event
from app.rules.evaluator import PT, DealFacts, facts_from_state


@dataclass(frozen=True)
class WarrantyLeft:
    months: int | None
    miles: int | None


def _months_between(start: date, end: date) -> int:
    return max(0, (end.year - start.year) * 12 + end.month - start.month - (1 if end.day < start.day else 0))


def warranty_left(vehicle: dict[str, Any], on: date) -> WarrantyLeft:
    """Remaining manufacturer warranty on the deal date.

    With an in_service_date, months and miles are the warranty's full terms: a new vehicle has all of them (the
    warranty starts at delivery), a used one loses the months since in-service and the miles on the odometer.
    Without one, the DMS recorded what is left (the synthetic generator does this), and the values are used as given.
    """
    w = vehicle.get("manufacturer_warranty") or {}
    if not w:
        return WarrantyLeft(None, None)
    months, miles = int(w["months"]), int(w["miles"])
    start = w.get("in_service_date")
    if start is None or vehicle.get("condition") == "new":
        return WarrantyLeft(months, miles)
    elapsed = _months_between(date.fromisoformat(str(start)), on)
    return WarrantyLeft(max(0, months - elapsed), max(0, miles - int(vehicle.get("odometer") or 0)))


def _product(state: dict[str, Any], product_type: str) -> dict[str, Any] | None:
    return next(
        (p for p in state.get("products", {}).values() if p.get("product_type") == product_type), None
    )


def benefit_provider(
    state: dict[str, Any], computed: dict[str, Any], on: date
) -> Callable[[str], dict[str, Any] | None]:
    cache: dict[str, dict[str, Any] | None] = {}

    def gap() -> dict[str, Any] | None:
        product, vehicle = _product(state, "GAP"), state.get("vehicle") or {}
        financed, apr, term = computed.get("amount_financed"), state.get("apr"), state.get("term_months")
        if (
            product is None
            or not vehicle.get("book_value")
            or financed is None
            or apr is None
            or term is None
        ):
            return None
        max_benefit = (product.get("coverage") or {}).get("max_benefit")
        return gap_sim.simulate(
            amount_financed=Decimal(str(financed)), apr=Decimal(str(apr)), term_months=int(term),
            book_value=Decimal(str(vehicle["book_value"])), rates=rates_for(vehicle),
            max_benefit=Decimal(str(max_benefit)) if max_benefit else None,
        )  # fmt: skip

    def vsc() -> dict[str, Any] | None:
        product, vehicle = _product(state, "VSC"), state.get("vehicle") or {}
        if product is None or not product.get("term_months") or not vehicle:
            return None
        left = warranty_left(vehicle, on)
        if left.months is None and left.miles is None:
            return None
        start = int((product.get("coverage") or {}).get("starts_after_months") or 0)
        return vsc_sim.simulate(term_months=int(product["term_months"]), term_miles=product.get("term_miles"),
                                warranty_months=left.months, warranty_miles=left.miles,
                                starts_after_months=start)  # fmt: skip

    def provide(name: str) -> dict[str, Any] | None:
        if name not in cache:
            cache[name] = gap() if name == "gap" else vsc() if name == "vsc" else None
        return cache[name]

    return provide


def since_first_agreed(projections: list[Projection]) -> dict[str, str | None]:
    """computed.v1_monthly_payment, computed.v1_total_of_payments and computed.total_of_payments_change_since_v1:
    the first agreed version (v1: price accepted and the first finance terms) against the current one."""
    v1 = [p for p in projections if p.version_no == 1]
    out: dict[str, str | None] = {"v1_monthly_payment": None, "v1_total_of_payments": None,
                                  "total_of_payments_change_since_v1": None}  # fmt: skip
    if not v1:
        return out
    first, now = v1[-1].computed, projections[-1].computed
    out["v1_monthly_payment"], out["v1_total_of_payments"] = (
        first.get("monthly_payment"),
        first.get("total_of_payments"),
    )
    if first.get("total_of_payments") is not None and now.get("total_of_payments") is not None:
        out["total_of_payments_change_since_v1"] = money_str(
            Decimal(str(now["total_of_payments"])) - Decimal(str(first["total_of_payments"]))
        )
    return out


def build(
    events: list[ProjectorEvent], *, dealer_state: str = "CA", tax_rate: Decimal = Decimal("0"),
    params: dict[str, Any] | None = None, as_of_seq: int | None = None,
    outlier: Callable[[str], Decimal | None] | None = None,
) -> tuple[DealContext, DealFacts]:  # fmt: skip
    """Context at as_of_seq (default: the last event). Events after it are not visible to the checks."""
    upto = [e for e in events if as_of_seq is None or e.seq <= as_of_seq]
    if not upto:
        raise ValueError("a deal context needs at least one event")
    projections = replay(upto, tax_rate)
    last = projections[-1]
    created = next((e.occurred_at for e in upto if e.event_type == "DEAL_CREATED"), upto[0].occurred_at)
    facts = facts_from_state(last.state, dealer_state, created)
    on = (facts.contract_signed_at or upto[-1].occurred_at).astimezone(PT).date()
    ctx = DealContext(
        state=last.state,
        computed={**last.computed, **since_first_agreed(projections)},
        events=[Event(e.seq, e.event_type, e.payload, e.occurred_at, e.event_id) for e in upto],
        versions=[(e.seq, p.state) for e, p in zip(upto, projections, strict=True)],
        params=params or {},
        dealer_state=dealer_state,
        benefit=benefit_provider(last.state, last.computed, on),
        outlier=outlier or (lambda _t: None),
    )
    return ctx, facts
