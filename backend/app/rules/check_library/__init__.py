"""The check library (spec 9.3): 14 generic operations plus all, any and not. Every operation returns True, False or
None (unknown: data missing) together with evidence: the paths, values, event ids and one sentence.

all is False if any child is False, else unknown if any child is unknown. any is True if any child is True, else
unknown if any child is unknown. not swaps True and False.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.rules import card_schema as cs
from app.rules.check_library.context import ABSENT, MISSING, DealContext, Event, as_number, compare

Tri = bool | None


@dataclass
class Outcome:
    result: Tri
    evidence: list[dict[str, Any]] = field(default_factory=list)


def _ev(op: str, result: Tri, sentence: str, **data: Any) -> Outcome:
    clean = {k: _jsonable(v) for k, v in data.items()}
    return Outcome(result, [{"op": op, "result": result, "sentence": sentence, **clean}])


def _jsonable(v: Any) -> Any:
    if v is ABSENT or v is MISSING:
        return repr(v)
    if isinstance(v, Decimal):
        return format(v, "f")
    if isinstance(v, Event):
        return {"seq": v.seq, "type": v.type, "event_id": v.id}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    return v


def _value(v: Any, ctx: DealContext) -> Any:
    if isinstance(v, cs.ParamRef):
        return ctx.params.get(v.param, MISSING)
    return v


def evaluate(check: Any, ctx: DealContext) -> Outcome:
    fn = _OPS.get(type(check))
    if fn is None:
        raise TypeError(f"no operation for {type(check).__name__}")
    result: Outcome = fn(check, ctx)
    return result


# --- combinators -----------------------------------------------------------------------------------


def _all(c: cs.All, ctx: DealContext) -> Outcome:
    outs = [evaluate(x, ctx) for x in c.of]
    ev = [e for o in outs for e in o.evidence]
    if any(o.result is False for o in outs):
        return Outcome(False, ev)
    if any(o.result is None for o in outs):
        return Outcome(None, ev)
    return Outcome(True, ev)


def _any(c: cs.AnyOf, ctx: DealContext) -> Outcome:
    outs = [evaluate(x, ctx) for x in c.of]
    ev = [e for o in outs for e in o.evidence]
    if any(o.result is True for o in outs):
        return Outcome(True, ev)
    if any(o.result is None for o in outs):
        return Outcome(None, ev)
    return Outcome(False, ev)


def _not(c: cs.Not, ctx: DealContext) -> Outcome:
    o = evaluate(c.item, ctx)
    return Outcome(None if o.result is None else not o.result, o.evidence)


# --- field operations ------------------------------------------------------------------------------


def _threshold(c: cs.Threshold, ctx: DealContext) -> Outcome:
    actual, target = ctx.resolve(c.path), _value(c.value, ctx)
    if actual is ABSENT:
        return _ev("threshold", False, f"{c.path}: the product is not on the deal", path=c.path)
    if actual is MISSING or target is MISSING:
        return _ev("threshold", None, f"{c.path} is missing", path=c.path)
    ok = compare(actual, c.cmp, target)
    return _ev("threshold", ok, f"{c.path} = {_jsonable(actual)} ({c.cmp} {_jsonable(target)}: {'yes' if ok else 'no'})",
               path=c.path, value=actual, target=target)  # fmt: skip


def _compare_fields(c: cs.CompareFields, ctx: DealContext) -> Outcome:
    left, right = ctx.resolve(c.left), ctx.resolve(c.right)
    if ABSENT in (left, right):
        return _ev(
            "compare_fields", False, "a compared product is not on the deal", left=c.left, right=c.right
        )
    if MISSING in (left, right):
        return _ev("compare_fields", None, "a compared value is missing", left=c.left, right=c.right)
    if c.tolerance is not None and c.cmp in ("==", "!="):
        nl, nr = as_number(left), as_number(right)
        if nl is not None and nr is not None:
            close = abs(nl - nr) <= Decimal(c.tolerance)
            ok = close if c.cmp == "==" else not close
            return _ev(
                "compare_fields",
                ok,
                f"{c.left} vs {c.right} within {c.tolerance}: {close}",
                left=left,
                right=right,
            )
    ok = compare(left, c.cmp, right)
    return _ev(
        "compare_fields", ok, f"{c.left} {c.cmp} {c.right}: {'yes' if ok else 'no'}", left=left, right=right
    )


def _ratio(c: cs.Ratio, ctx: DealContext) -> Outcome:
    num, den, target = ctx.resolve(c.numerator), ctx.resolve(c.denominator), _value(c.value, ctx)
    if ABSENT in (num, den):
        return _ev("ratio", False, "a product in the ratio is not on the deal")
    n, d = as_number(num), as_number(den)
    if n is None or d is None or d == 0 or target is MISSING:
        return _ev("ratio", None, "the ratio cannot be computed", numerator=num, denominator=den)
    r = (n / d).quantize(Decimal("0.0001"))
    ok = compare(r, c.cmp, target)
    return _ev("ratio", ok, f"{c.numerator} / {c.denominator} = {r} ({c.cmp} {_jsonable(target)})", ratio=r)


# --- event operations ------------------------------------------------------------------------------


def _temporal_order(c: cs.TemporalOrder, ctx: DealContext) -> Outcome:
    anchor = ctx.select(c.first, default_nth="first")
    if anchor is None:
        return _ev("temporal_order", None, f"no {c.first.type} event to compare against")
    later = [e for e in ctx.matching(c.then) if e.seq > anchor.seq]
    if later:
        return _ev("temporal_order", True, f"{c.then.type} at event {later[0].seq} came after {c.first.type} at event {anchor.seq}",
                   anchor=anchor, events=later)  # fmt: skip
    return _ev(
        "temporal_order", False, f"no {c.then.type} after {c.first.type} (event {anchor.seq})", anchor=anchor
    )


def _changed_after(c: cs.ChangedAfter, ctx: DealContext) -> Outcome:
    anchor = ctx.select(c.after, default_nth="first")
    if anchor is None:
        return _ev("changed_after", None, f"no {c.after.type} event to measure from")
    base_state = ctx.state_at(anchor.seq)
    if base_state is None:
        return _ev("changed_after", None, "no deal version at the anchor event")
    # The value at the anchor, or, if it was not set yet (finance terms come after PRICE_ACCEPTED), the first value
    # set after it: setting a value for the first time is not a change.
    base = ctx.resolve(c.path, base_state)
    signed = next((e.seq for e in ctx.events if e.type == "CONTRACT_SIGNED"), None)
    for seq, st in ctx.versions:
        if seq <= anchor.seq or (signed is not None and seq >= signed):
            continue
        v = ctx.resolve(c.path, st)
        if v is MISSING or v is ABSENT:
            continue
        if base is MISSING or base is ABSENT:
            base = v
            continue
        nb, nv = as_number(base), as_number(v)
        changed = (nv != nb) if (nb is not None and nv is not None) else (v != base)
        if c.change == "increase":
            changed = nb is not None and nv is not None and nv > nb
        elif c.change == "decrease":
            changed = nb is not None and nv is not None and nv < nb
        if changed:
            return _ev("changed_after", True, f"{c.path} went from {_jsonable(base)} to {_jsonable(v)} at event {seq}, after {c.after.type}",
                       anchor=anchor, before=base, after=v, seq=seq)  # fmt: skip
    return _ev(
        "changed_after",
        False,
        f"{c.path} did not {c.change if c.change != 'any' else 'change'} after {c.after.type}",
        anchor=anchor,
    )


def _before_limit(ctx: DealContext, before: cs.Selector | None) -> int | None:
    if before is None:
        return None
    anchor = ctx.select(before, default_nth="first")
    return anchor.seq if anchor else None


def _event_present(c: cs.EventPresent, ctx: DealContext) -> Outcome:
    limit = _before_limit(ctx, c.before)
    found = [e for e in ctx.matching(c.event) if limit is None or e.seq < limit]
    where = f" {c.event.where}" if c.event.where else ""
    scope = f" before {c.before.type}" if c.before else ""
    return _ev(
        "event_present",
        bool(found),
        f"{c.event.type}{where}{scope}: {'found' if found else 'not found'}",
        events=found,
    )


def _event_absent(c: cs.EventAbsent, ctx: DealContext) -> Outcome:
    o = _event_present(cs.EventPresent(op="event_present", event=c.event, before=c.before), ctx)
    o.result = not o.result
    o.evidence[0]["op"] = "event_absent"
    o.evidence[0]["result"] = o.result
    return o


def _field_missing(c: cs.FieldMissing, ctx: DealContext) -> Outcome:
    events = ctx.matching(c.event)
    lacking = [e for e in events if e.payload.get(c.field) in (None, "")]
    if not events:
        return _ev("field_missing", False, f"no {c.event.type} events")
    return _ev(
        "field_missing",
        bool(lacking),
        f"{len(lacking)} of {len(events)} {c.event.type} events lack {c.field}",
        events=lacking,
    )


def _document_present(c: cs.DocumentPresent, ctx: DealContext) -> Outcome:
    where: dict[str, Any] = {"doc_type": c.doc_type}
    if c.signed is not None:
        where["signed"] = c.signed
    sel = cs.Selector(type="DOCUMENT_ATTACHED", where=where)
    o = _event_present(cs.EventPresent(op="event_present", event=sel, before=c.before), ctx)
    o.evidence[0]["op"] = "document_present"
    return o


# --- product and model operations ------------------------------------------------------------------


def _product_present(c: cs.ProductPresent, ctx: DealContext) -> Outcome:
    found = ctx.products_of(c.product_type)
    return _ev("product_present", bool(found), f"{c.product_type} {'is' if found else 'is not'} on the deal",
               products=[p.get("product_id") for p in found])  # fmt: skip


def _duplicate_product(c: cs.DuplicateProduct, ctx: DealContext) -> Outcome:
    kind = c.product_type or c.coverage_kind or ""
    found = ctx.products_of(kind)
    return _ev("duplicate_product", len(found) >= 2, f"{len(found)} {kind} products on the deal",
               products=[p.get("product_id") for p in found])  # fmt: skip


def _coverage_overlap(c: cs.CoverageOverlap, ctx: DealContext) -> Outcome:
    if not ctx.products_of(c.product_type):
        return _ev("coverage_overlap", False, f"no {c.product_type} on the deal")
    sim = ctx.benefit("vsc") if c.product_type == "VSC" else None
    need = _value(c.min_overlap_months, ctx)
    if sim is None or need is MISSING:
        return _ev("coverage_overlap", None, "warranty or contract terms are missing")
    overlap = int(sim["overlap_months"])
    ok = overlap >= int(need)
    return _ev("coverage_overlap", ok, f"{c.product_type} overlaps the manufacturer warranty by {overlap} months (needs {need})",
               overlap_months=overlap, assumptions=sim.get("assumptions"))  # fmt: skip


def _benefit_simulation(c: cs.BenefitSimulation, ctx: DealContext) -> Outcome:
    sim = ctx.benefit(c.product)
    target = _value(c.value, ctx)
    if sim is None or c.metric not in sim or target is MISSING:
        return _ev("benefit_simulation", None, f"the {c.product} simulation needs data that is missing")
    v = sim[c.metric]
    ok = compare(v, c.cmp, target)
    return _ev("benefit_simulation", ok, f"simulated {c.product} {c.metric} = {_jsonable(v)} ({c.cmp} {_jsonable(target)})",
               value=v, assumptions=sim.get("assumptions"))  # fmt: skip


def _outlier_score(c: cs.OutlierScore, ctx: DealContext) -> Outcome:
    if not ctx.products_of(c.product_type):
        return _ev("outlier_score", False, f"no {c.product_type} on the deal")
    pct = ctx.outlier(c.product_type)
    target = _value(c.value, ctx)
    if pct is None or target is MISSING:
        return _ev("outlier_score", None, "no active pricing model score")
    ok = compare(pct, c.cmp, target)
    return _ev(
        "outlier_score",
        ok,
        f"{c.product_type} price percentile {pct} ({c.cmp} {_jsonable(target)})",
        percentile=pct,
    )


def _needs_new_check(c: cs.NeedsNewCheck, ctx: DealContext) -> Outcome:
    return _ev("needs_new_check", None, f"new check type needed: {c.description}")


_OPS: dict[type, Any] = {
    cs.All: _all, cs.AnyOf: _any, cs.Not: _not, cs.Threshold: _threshold, cs.CompareFields: _compare_fields,
    cs.Ratio: _ratio, cs.TemporalOrder: _temporal_order, cs.ChangedAfter: _changed_after,
    cs.EventPresent: _event_present, cs.EventAbsent: _event_absent, cs.FieldMissing: _field_missing,
    cs.DocumentPresent: _document_present, cs.ProductPresent: _product_present, cs.DuplicateProduct: _duplicate_product,
    cs.CoverageOverlap: _coverage_overlap, cs.BenefitSimulation: _benefit_simulation, cs.OutlierScore: _outlier_score,
    cs.NeedsNewCheck: _needs_new_check,
}  # fmt: skip
