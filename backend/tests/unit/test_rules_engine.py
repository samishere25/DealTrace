"""Phase 6 (2/3): check library, evaluator, quote verifier, semantic diff, benefit, graph, what-if, state machine."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.benefit import gap as gap_sim
from app.benefit import vsc as vsc_sim
from app.benefit.depreciation import Rates
from app.benefit.verdict import benefit_checks
from app.core import textfmt
from app.core.errors import InvalidTransition
from app.diff.semantic_diff import semantic_diff, version_diff
from app.events import catalog
from app.events.projector import ProjectorEvent, replay
from app.events.views import EventRow, VersionRow, build_versions
from app.finance.graph import dependency_graph, topological_order
from app.finance.whatif import what_if
from app.regwatch.quote_verifier import normalise, verify
from app.rules import card_schema as cs
from app.rules.check_library import evaluate
from app.rules.check_library.context import ABSENT, MISSING, DealContext
from app.rules.deal_context import WarrantyLeft, build, warranty_left
from app.rules.evaluator import DealFacts, applies, evaluate_card, expectation_of, params_of, select_version
from app.rules.versioning import (
    SUPERSEDED_DRAFT,
    CitedDocument,
    Request,
    ValidationSummary,
    VersionFacts,
    activation_blockers,
    check,
)
from tests.fixtures.hero import hero_events

T0 = datetime(2026, 10, 20, 17, 0, tzinfo=UTC)


def hero_projector_events() -> list[ProjectorEvent]:
    return [ProjectorEvent(i, t, catalog.normalise(t, p), at, f"ev-{i}")
            for i, (t, p, at) in enumerate(hero_events(), start=1)]  # fmt: skip


@pytest.fixture(scope="module")
def hero() -> tuple[DealContext, DealFacts]:
    return build(hero_projector_events())


def ok(check_dict: dict[str, Any], ctx: DealContext) -> bool | None:
    node = cs.RuleCard.model_validate(card_dict(check_dict)).check
    return evaluate(node, ctx).result


def card_dict(check_dict: dict[str, Any], **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "rule_key": "CA.TEST.SAMPLE", "title": "Sample", "summary": "A test card.", "jurisdiction": "US-CA",
        "category": "add_on",
        "applies_to": {"dealer_state": ["CA"], "transaction": ["retail_installment", "cash"],
                       "vehicle": {"condition": ["new", "used"], "gvwr_lbs_max": 9999}, "date_basis": "contract_signed_at"},
        "inputs": [], "check": check_dict, "parameters": {}, "severity": "medium",
        "exposure": {"path": "products[GAP].price"},
        "finding": {"label": cs.LAW_LABEL, "title_template": "GAP at {products[GAP].price}",
                    "explanation_template": "Term {state.term_months} months; floor {param.floor}.", "evidence": []},
        "citations": [{"document_external_id": "CA-CIV-1784.42", "section_ref": "(a)", "quote": "q"}],
    }  # fmt: skip
    base.update(over)
    return base


def card(check_dict: dict[str, Any], **over: Any) -> cs.RuleCard:
    return cs.RuleCard.model_validate(card_dict(check_dict, **over))


# --- data paths and absent/missing semantics -----------------------------------------------------------------


def test_paths_resolve_on_the_hero_deal(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    assert ctx.resolve("state.term_months") == 72
    assert ctx.resolve("state.products_total") == "3300.00"
    assert ctx.resolve("computed.total_of_payments") == "39402.96"
    assert ctx.resolve("products[GAP].price") == "900.00"
    assert ctx.resolve("products[THEFT].price") is ABSENT
    assert ctx.resolve("products[VSC].coverage.nitrogen_purity_pct") is MISSING
    assert len(ctx.resolve("events.PRODUCT_ADDED")) == 2
    with pytest.raises(ValueError):
        ctx.resolve("nowhere.at_all")


def test_absent_product_is_false_and_missing_field_is_unknown(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    assert ok({"op": "threshold", "path": "products[THEFT].price", "cmp": ">", "value": "0"}, ctx) is False
    assert (
        ok({"op": "threshold", "path": "products[GAP].coverage.deductible", "cmp": ">", "value": "0"}, ctx)
        is None
    )


# --- the 14 operations ---------------------------------------------------------------------------------------


def test_field_operations(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    assert ok({"op": "threshold", "path": "state.term_months", "cmp": ">", "value": 60}, ctx) is True
    assert (
        ok(
            {
                "op": "compare_fields",
                "left": "products[VSC].price",
                "cmp": ">",
                "right": "products[GAP].price",
            },
            ctx,
        )
        is True
    )
    assert ok({"op": "compare_fields", "left": "products[GAP].price", "cmp": "==", "right": "products[GAP].dealer_cost",
               "tolerance": "700.00"}, ctx) is True  # fmt: skip
    assert ok({"op": "ratio", "numerator": "products[GAP].dealer_cost", "denominator": "products[GAP].price",
               "cmp": "<", "value": "0.5"}, ctx) is True  # fmt: skip


def test_event_operations(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    terms = {"type": "TERMS_ACCEPTED"}
    gap_added = {"type": "PRODUCT_ADDED", "where": {"product_type": "GAP"}}
    assert ok({"op": "temporal_order", "first": terms, "then": gap_added}, ctx) is True
    assert ok({"op": "temporal_order", "first": gap_added, "then": terms}, ctx) is False
    assert ok({"op": "changed_after", "path": "state.term_months", "after": {"type": "PRICE_ACCEPTED"},
               "change": "increase"}, ctx) is True  # fmt: skip
    assert (
        ok({"op": "changed_after", "path": "state.apr", "after": {"type": "LENDER_DECISION"}}, ctx) is False
    )
    signed = {"type": "CONTRACT_SIGNED"}
    warning = {"type": "DISCLOSURE_PRESENTED", "where": {"disclosure_type": "lower_payment_warning"}}
    assert ok({"op": "event_absent", "event": warning, "before": signed}, ctx) is True
    assert ok({"op": "event_present", "event": {"type": "DISCLOSURE_PRESENTED",
               "where": {"disclosure_type": "total_of_payments"}}, "before": signed}, ctx) is True  # fmt: skip
    assert ok({"op": "field_missing", "event": {"type": "TERM_CHANGED"}, "field": "reason_code"}, ctx) is True
    assert (
        ok({"op": "document_present", "doc_type": "retail_installment_contract", "signed": True}, ctx) is True
    )
    assert ok({"op": "document_present", "doc_type": "three_day_cancel_notice"}, ctx) is False


def test_temporal_order_without_anchor_is_unknown(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    assert (
        ok(
            {"op": "temporal_order", "first": {"type": "DEAL_UNWOUND"}, "then": {"type": "PRODUCT_ADDED"}},
            ctx,
        )
        is None
    )


def test_product_and_model_operations(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    assert ok({"op": "product_present", "product_type": "VSC"}, ctx) is True
    assert ok({"op": "duplicate_product", "product_type": "GAP"}, ctx) is False
    assert ok({"op": "coverage_overlap", "product_type": "VSC", "min_overlap_months": 36}, ctx) is True
    assert ok({"op": "coverage_overlap", "product_type": "VSC", "min_overlap_months": 37}, ctx) is False
    assert ok({"op": "benefit_simulation", "product": "gap", "metric": "max_expected_payout", "cmp": ">",
               "value": "0"}, ctx) is True  # fmt: skip
    assert ok({"op": "outlier_score", "product_type": "GAP", "cmp": ">=", "value": "0.95"}, ctx) is None
    scored = DealContext(
        ctx.state, ctx.computed, ctx.events, ctx.versions, outlier=lambda _t: Decimal("0.97")
    )
    assert ok({"op": "outlier_score", "product_type": "GAP", "cmp": ">=", "value": "0.95"}, scored) is True
    assert ok({"op": "outlier_score", "product_type": "THEFT", "cmp": ">=", "value": "0.95"}, scored) is False
    assert ok({"op": "needs_new_check", "description": "oral statements"}, ctx) is None


def test_three_valued_combinators(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    t = {"op": "product_present", "product_type": "GAP"}
    f = {"op": "product_present", "product_type": "THEFT"}
    u = {"op": "needs_new_check", "description": "x"}
    assert ok({"op": "all", "of": [t, u]}, ctx) is None
    assert ok({"op": "all", "of": [f, u]}, ctx) is False
    assert ok({"op": "any", "of": [t, u]}, ctx) is True
    assert ok({"op": "any", "of": [f, u]}, ctx) is None
    assert ok({"op": "not", "item": t}, ctx) is False
    assert ok({"op": "not", "item": u}, ctx) is None


def test_param_refs_resolve_and_must_exist(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    c = card({"op": "threshold", "path": "products[GAP].price", "cmp": ">", "value": {"param": "floor"}},
             parameters={"floor": {"value": "500.00", "type": "money", "tunable": True}})  # fmt: skip
    assert params_of(c) == {"floor": Decimal("500.00")}
    assert params_of(c, {"floor": "1000.00"}) == {"floor": Decimal("1000.00")}
    ctx.params = params_of(c)
    assert evaluate(c.check, ctx).result is True
    with pytest.raises(ValueError, match="undefined parameters"):
        card({"op": "threshold", "path": "state.apr", "cmp": ">", "value": {"param": "nope"}})


def test_card_label_matches_the_lane() -> None:
    chk = {"op": "product_present", "product_type": "GAP"}
    with pytest.raises(ValueError, match=r"finding\.label"):
        card(chk, jurisdiction="POLICY", rule_key="DT.POLICY.SAMPLE")
    policy = card_dict(chk, jurisdiction="POLICY", rule_key="DT.POLICY.SAMPLE")
    policy["finding"]["label"] = cs.POLICY_LABEL
    assert cs.RuleCard.model_validate(policy).is_policy


def test_compute_inputs_lists_every_path() -> None:
    c = card({"op": "all", "of": [{"op": "threshold", "path": "state.apr", "cmp": ">", "value": "5"},
                                  {"op": "temporal_order", "first": {"type": "TERMS_ACCEPTED"}, "then": {"type": "PRODUCT_ADDED"}}]})  # fmt: skip
    assert cs.compute_inputs(c.check) == ["events.PRODUCT_ADDED", "events.TERMS_ACCEPTED", "state.apr"]


# --- evaluator -----------------------------------------------------------------------------------------------


def test_evaluate_card_fires_with_rendered_text_and_exposure(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, facts = hero
    c = card({"op": "threshold", "path": "products[GAP].price", "cmp": ">", "value": {"param": "floor"}},
             parameters={"floor": {"value": "500.00", "type": "money"}})  # fmt: skip
    ctx.params = params_of(c)
    r = evaluate_card(c, ctx, facts)
    assert r.result == "fire" and expectation_of(r.result) == "fire"
    assert r.title == "GAP at $900.00"
    assert r.explanation == "Term 72 months; floor $500.00."
    assert r.exposure_usd == Decimal("900.00")
    assert r.label == cs.LAW_LABEL
    assert r.basis_date == date(2026, 10, 20)


def test_result_mapping(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, facts = hero
    assert (
        evaluate_card(card({"op": "product_present", "product_type": "THEFT"}), ctx, facts).result == "pass"
    )
    unknown = card({"op": "threshold", "path": "products[GAP].coverage.deductible", "cmp": ">", "value": "0"})
    assert evaluate_card(unknown, ctx, facts).result == "insufficient_data"
    broken = card({"op": "threshold", "path": "state.vehicle.make", "cmp": ">", "value": "5"})
    assert evaluate_card(broken, ctx, facts).result == "error"
    elsewhere = card({"op": "product_present", "product_type": "GAP"},
                     applies_to={"dealer_state": ["NV"], "transaction": ["retail_installment"], "date_basis": "contract_signed_at"})  # fmt: skip
    r = evaluate_card(elsewhere, ctx, facts)
    assert r.result == "not_applicable" and expectation_of(r.result) == "not_applicable"
    assert expectation_of("insufficient_data") == "no_fire"


def test_applies_to_scope(hero: tuple[DealContext, DealFacts]) -> None:
    _, facts = hero
    assert facts.transaction == "retail_installment" and facts.vehicle_condition == "new"
    used_only = card({"op": "product_present", "product_type": "GAP"},
                     applies_to={"dealer_state": ["CA"], "transaction": ["retail_installment"],
                                 "vehicle": {"condition": ["used"]}, "date_basis": "contract_signed_at"})  # fmt: skip
    assert applies(used_only, facts)[0] is False
    heavy = DealFacts("CA", "cash", "new", 12000, None, None, None)
    assert applies(card({"op": "product_present", "product_type": "GAP"}), heavy) == (
        False,
        "GVWR 12000 lbs is above 9999 lbs",
    )


def test_basis_date_uses_pacific_time() -> None:
    late = datetime(2026, 10, 1, 6, 30, tzinfo=UTC)  # 11:30 PM on Sep 30 in Los Angeles
    facts = DealFacts("CA", "cash", "new", 4000, late, late, late)
    assert facts.basis_date("contract_signed_at") == date(2026, 9, 30)


class _V:
    def __init__(self, start: date, end: date | None) -> None:
        self.effective_from, self.effective_to = start, end


def test_select_version_by_effective_range() -> None:
    old, new = _V(date(2026, 1, 1), date(2026, 10, 1)), _V(date(2026, 10, 1), None)
    assert select_version([old, new], date(2026, 9, 30)) is old
    assert select_version([old, new], date(2026, 10, 1)) is new
    assert select_version([new], date(2025, 12, 31)) is None


# --- benefit simulators ----------------------------------------------------------------------------------------


def test_gap_simulation_has_assumptions_and_respects_cap() -> None:
    rates = Rates(Decimal("0.23"), Decimal("0.125"), "test")
    sim = gap_sim.simulate(amount_financed=Decimal("31300"), apr=Decimal("7.9"), term_months=72,
                           book_value=Decimal("34000"), rates=rates, max_benefit=Decimal("500"))  # fmt: skip
    assert sim["max_expected_payout"] == Decimal("500.00")
    assert len(sim["curve"]) == 72 and sim["assumptions"]["depreciation_source"] == "test"
    low = gap_sim.simulate(amount_financed=Decimal("10000"), apr=Decimal("5"), term_months=36,
                           book_value=Decimal("34000"), rates=rates)  # fmt: skip
    assert low["max_expected_payout"] == Decimal("0.00") and low["months_with_benefit"] == 0
    assert gap_sim.balance_after(Decimal("1000"), Decimal("0"), 10, 5) == Decimal("500")


def test_vsc_overlap_and_warranty_left() -> None:
    sim = vsc_sim.simulate(term_months=72, term_miles=75000, warranty_months=36, warranty_miles=36000)
    assert (sim["overlap_months"], sim["uncovered_months"], sim["overlap_ratio"]) == (
        36,
        36,
        Decimal("0.5000"),
    )
    assert (
        vsc_sim.simulate(term_months=48, term_miles=None, warranty_months=60, warranty_miles=24000)[
            "overlap_months"
        ]
        == 24
    )
    used = {"condition": "used", "odometer": 30000,
            "manufacturer_warranty": {"months": 36, "miles": 36000, "in_service_date": "2024-10-20"}}  # fmt: skip
    assert warranty_left(used, date(2026, 10, 20)) == WarrantyLeft(12, 6000)


def test_hero_benefit_checks_match_data_md(hero: tuple[DealContext, DealFacts]) -> None:
    ctx, _ = hero
    checks = {c["product_code"]: c for c in benefit_checks("DT-10482", ctx.state, ctx.computed, ctx.benefit)}
    assert checks["GAP"]["verdict"] == "Likely benefit" and checks["GAP"]["inputs"]["ltv"] == 0.921
    assert checks["VSC"]["verdict"] == "Partial benefit"
    assert checks["VSC"]["inputs"]["warranty_overlap_months"] == 36 and checks["VSC"]["score"] == 49


# --- quote verifier ------------------------------------------------------------------------------------------


SECTION = ("(a) A dealer shall not charge for an add-on product that provides no benefit to the consumer.\n"
           "(b) The dealer shall provide a \u201cseparate\u201d   notice.\n(5) Nitrogen-filled tires.")  # fmt: skip


def test_quote_verified_with_original_offsets() -> None:
    q = "A dealer shall not charge for an add-on product that provides no benefit"
    r = verify(q, SECTION)
    assert r.verification == "verified" and SECTION[r.char_start : r.char_end] == q


def test_quote_normalises_curly_quotes_dashes_and_spaces() -> None:
    assert normalise("a\u00a0\u2013 b \u201cc\u201d").text == 'a - b "c"'
    q = 'The dealer shall provide a "separate" notice.'
    r = verify(q, SECTION)
    assert r.verification == "verified"
    assert SECTION[r.char_start : r.char_end].startswith("The dealer") and SECTION[r.char_end - 1] == "."


def test_short_quote_needs_a_complete_subdivision() -> None:
    assert verify("Nitrogen-filled tires.", SECTION).verification == "verified"
    assert verify("Nitrogen-filled", SECTION).verification == "mismatch"
    assert verify("an add-on product", SECTION).verification == "mismatch"


def test_quote_failures() -> None:
    assert verify("<<PASTE the official text of (a) here>>", SECTION).reason.startswith("quote is still")
    assert (
        verify("A dealer shall not charge for any product whatsoever at all", SECTION).verification
        == "mismatch"
    )
    assert verify("A dealer shall not charge for an add-on product", None).reason.startswith("section_ref")


# --- semantic diff, graph, what-if ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def hero_versions() -> tuple[list[Any], list[VersionRow]]:
    events = hero_projector_events()
    projections = replay(events)
    rows = [
        VersionRow(e.seq, p.version_no, p.state, p.computed) for e, p in zip(events, projections, strict=True)
    ]
    erows = {e.seq: EventRow(e.event_id or "", e.seq, e.event_type, e.occurred_at, "FM-02", e.payload, "h", "p")
             for e in events}  # fmt: skip
    return build_versions(rows, erows), rows


def test_semantic_diff_effects_on_the_hero_deal(hero_versions: tuple[list[Any], list[VersionRow]]) -> None:
    _, rows = hero_versions
    v1 = [r for r in rows if r.version_no == 1][-1]
    changes = semantic_diff(v1.state, rows[-1].state, versions=[(r.seq, r.state) for r in rows],
                            event_ids={r.seq: f"ev-{r.seq}" for r in rows})  # fmt: skip
    kinds = [c.kind for c in changes]
    assert kinds == ["term_changed", "product_added", "product_added"]
    term = changes[0]
    assert (term.from_, term.to, term.after_price_accepted) == (60, 72, True)
    assert term.event_id == f"ev-{term.seq}" and term.monthly_effect is not None and term.monthly_effect < 0
    gap = changes[1]
    assert gap.to == "900.00" and gap.total_effect is not None and gap.total_effect > Decimal("900")


def test_version_diff_matches_the_frontend(hero_versions: tuple[list[Any], list[VersionRow]]) -> None:
    versions, _ = hero_versions
    d = version_diff(versions[0], versions[-1], "DT-10482")
    assert d["has_changes"] and [p["code"] for p in d["products_added"]] == ["GAP", "VSC"]
    by = {c["field"]: c for c in d["changes"]}
    assert by["term_months"]["delta"] == 12
    assert by["total_of_payments"]["delta"] == Decimal("5418.96")


def test_dependency_graph_headline(hero_versions: tuple[list[Any], list[VersionRow]]) -> None:
    versions, _ = hero_versions
    assert topological_order() == ["vehicle_price", "down_payment", "products", "apr", "term_months",
                                   "amount_financed", "monthly_payment", "total_of_payments"]  # fmt: skip
    g = dependency_graph("DT-10482", versions, 2, 3)
    e = g["explanation"]
    assert e["headline"] == ("Payment fell $85.89 because the term rose from 60 to 72 months, "
                             "even though $3,300.00 of products was added.")  # fmt: skip
    assert e["changed_inputs"] == ["term_months"]
    assert e["affected"] == ["monthly_payment", "total_of_payments"]
    assert (
        e["summary"]
        == "From v2 to v3, the monthly payment fell by $85.89 and the total of payments rose by $1,413.71."
    )


def test_what_if_removes_products(hero_versions: tuple[list[Any], list[VersionRow]]) -> None:
    versions, _ = hero_versions
    r = what_if(versions[-1], remove_products=["GAP", "VSC"], term_months=60)
    assert r["base"]["total_of_payments"] == Decimal("39402.96")
    assert r["scenario"]["amount_financed"] == Decimal("28000.00")
    assert r["scenario"]["monthly_payment"] == Decimal("566.40")
    assert r["difference"]["total_of_payments"] == Decimal("-5418.96")
    assert [p["code"] for p in r["removed_products"]] == ["GAP", "VSC"]


def test_text_formatting_matches_the_frontend() -> None:
    assert (
        textfmt.apr(Decimal("7.9")) == "7.9%"
        and textfmt.apr(7) == "7.0%"
        and textfmt.apr(Decimal("7.25")) == "7.25%"
    )
    assert textfmt.signed_money(Decimal("-19.14")) == "\u2212$19.14" and textfmt.signed_money(0) == "$0.00"
    assert (
        textfmt.lower_first("GAP waiver") == "GAP waiver"
        and textfmt.lower_first("Service contract") == "service contract"
    )


# --- state machine -------------------------------------------------------------------------------------------

AUTHOR, EDITOR, REVIEWER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
GOOD = ValidationSummary(True, True, 1, 1, True, True, True)
TODAY = date(2026, 12, 1)
IN_FORCE = [CitedDocument("Civ. Code 1784.42", "operative", date(2026, 10, 1), None)]


def facts(status: str, origin: str = "gold", start: date = date(2026, 10, 1)) -> VersionFacts:
    return VersionFacts(status, origin, AUTHOR, [EDITOR], start)


def test_illegal_and_actor_checks() -> None:
    with pytest.raises(InvalidTransition, match="cannot move"):
        check(facts("draft"), Request(to="approved", actor_id=REVIEWER))
    with pytest.raises(InvalidTransition, match="by the system"):
        check(facts("draft"), Request(to="in_review", actor_id=REVIEWER, validation=GOOD))
    with pytest.raises(InvalidTransition, match="needs a person"):
        check(facts("in_review"), Request(to="approved"))


def test_draft_to_review_needs_the_whole_validation_chain() -> None:
    check(facts("draft"), Request(to="in_review", validation=GOOD))
    with pytest.raises(InvalidTransition, match="has not run"):
        check(facts("draft"), Request(to="in_review"))
    bad = ValidationSummary(True, False, 1, 0, True, True, False)
    with pytest.raises(InvalidTransition, match=r"not every citation.*fire and one no_fire.*conflict"):
        check(facts("draft"), Request(to="in_review", validation=bad))


def test_only_ai_drafts_are_auto_rejected() -> None:
    check(facts("draft", "ai_draft"), Request(to="rejected", comment="auto:quote_mismatch"))
    with pytest.raises(InvalidTransition, match="stay in draft"):
        check(facts("draft", "gold"), Request(to="rejected", comment="auto:quote_mismatch"))
    with pytest.raises(InvalidTransition, match="auto:"):
        check(facts("draft", "ai_draft"), Request(to="rejected", comment="bad"))


def test_an_older_draft_of_any_origin_is_closed_as_superseded() -> None:
    reason = f"{SUPERSEDED_DRAFT} (version 2 of this rule is active)"
    for origin in ("gold", "human", "ai_draft"):
        check(facts("draft", origin), Request(to="rejected", comment=reason))
    with pytest.raises(InvalidTransition, match="Only an AI draft"):
        check(facts("draft", "gold"), Request(to="rejected", actor_id=REVIEWER, comment=reason))


def test_a_reviewer_can_reject_an_ai_draft_that_never_reached_review() -> None:
    check(
        facts("draft", "ai_draft"),
        Request(to="rejected", actor_id=REVIEWER, comment="Defines a term; no duty."),
    )
    with pytest.raises(InvalidTransition, match="comment"):
        check(facts("draft", "ai_draft"), Request(to="rejected", actor_id=REVIEWER, comment="  "))
    for origin in ("gold", "human"):
        with pytest.raises(InvalidTransition, match="Only an AI draft"):
            check(facts("draft", origin), Request(to="rejected", actor_id=REVIEWER, comment="No."))
    with pytest.raises(InvalidTransition, match="by the system"):
        check(facts("draft", "ai_draft"), Request(to="in_review", actor_id=REVIEWER, validation=GOOD))


def test_review_decisions_need_comments_and_four_eyes() -> None:
    with pytest.raises(InvalidTransition, match="comment"):
        check(facts("in_review"), Request(to="changes_requested", actor_id=REVIEWER, comment=" "))
    check(facts("in_review"), Request(to="rejected", actor_id=REVIEWER, comment="Wrong section."))
    check(facts("in_review"), Request(to="approved", actor_id=REVIEWER))
    for person in (AUTHOR, EDITOR):
        with pytest.raises(InvalidTransition, match="Four-eyes"):
            check(facts("in_review"), Request(to="approved", actor_id=person))
    check(facts("changes_requested"), Request(to="draft", actor_id=EDITOR))


def test_schedule_and_activation_gates() -> None:
    future = facts("approved", start=TODAY + timedelta(days=30))
    check(future, Request(to="scheduled", today=TODAY))
    with pytest.raises(InvalidTransition, match="takes effect"):
        check(future, Request(to="active", today=TODAY, cited=IN_FORCE))
    with pytest.raises(InvalidTransition, match="after today"):
        check(facts("approved"), Request(to="scheduled", today=TODAY))
    check(facts("approved"), Request(to="active", today=TODAY, cited=IN_FORCE))
    check(facts("scheduled"), Request(to="active", today=TODAY, cited=IN_FORCE))
    withdrawn = [CitedDocument("16 CFR 463", "withdrawn", date(2024, 1, 1), date(2025, 1, 1))]
    with pytest.raises(InvalidTransition, match="withdrawn"):
        check(facts("approved"), Request(to="active", today=TODAY, cited=withdrawn))
    check(facts("active"), Request(to="superseded"))
    check(facts("active"), Request(to="retired", actor_id=REVIEWER, comment="Repealed."))


def test_activation_blockers() -> None:
    start = date(2026, 10, 1)
    assert activation_blockers(start, []) == ["the rule cites no document"]
    assert activation_blockers(start, [CitedDocument("AB 1", "chaptered", None, None)]) == [
        "AB 1 is chaptered, not in force"
    ]
    late = CitedDocument("Civ. Code 2982.12", "operative", date(2027, 1, 1), None)
    assert activation_blockers(start, [late]) == ["Civ. Code 2982.12 is in force only from 2027-01-01"]
    assert (
        activation_blockers(start, [CitedDocument("DealTrace policy v1", "adopted", date(2026, 1, 1), None)])
        == []
    )
