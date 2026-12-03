"""Phase 6 (3/3): gold and policy cards, their fixtures, the policy document and the policy lane."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from app.dms_sim.issues import secondary_rows
from app.events import catalog
from app.events.projector import ProjectorEvent, replay
from app.regwatch.parse import extract
from app.regwatch.quote_verifier import verify
from app.regwatch.sections import split_ca_section, split_policy
from app.rules import card_schema as cs
from app.rules import deal_context, fixtures, gold
from app.rules.check_library import evaluate
from app.rules.evaluator import evaluate_card, params_of
from tests.fixtures.hero import hero_events

CARDS = gold.load_all()
CASES = [(f, t) for f in CARDS for t in f.tests]
# Their quotes were <<PASTE>> placeholders until 2026-12-03; review.quote_sources records the official source.
PASTED_CARDS = {"CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE", "CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE",
                "CA.CARS.LOWER_PAYMENT_WARNING", "CA.CARS.THREE_DAY_CANCEL_NOTICE"}  # fmt: skip
REPO = Path(__file__).resolve().parents[3]


def test_seventeen_cards_in_two_lanes() -> None:
    keys = {f.card.rule_key for f in CARDS}
    assert len(keys) == 17
    assert sum(f.card.is_policy for f in CARDS) == 8
    for f in CARDS:
        assert f.card.finding.label == (cs.POLICY_LABEL if f.card.is_policy else cs.LAW_LABEL)
        assert f.problems == [], f.card.rule_key
        assert sorted(f.card.inputs) == cs.compute_inputs(f.card.check)
        assert not cs.needs_new_check(f.card.check)


@pytest.mark.parametrize(("card_file", "test"), CASES, ids=[f"{f.card.rule_key}:{t.name}" for f, t in CASES])
def test_card_fixture_gives_its_expected_result(card_file: gold.CardFile, test: gold.CardTest) -> None:
    run = gold.run_test(card_file.card, test)
    assert run.passed, f"expected {test.expected}, got {run.result}: {run.detail.get('evidence')}"


def test_every_card_has_fire_and_no_fire_tests() -> None:
    for f in CARDS:
        expected = {t.expected for t in f.tests}
        assert {"fire", "no_fire"} <= expected, f.card.rule_key


def test_no_placeholder_quotes_are_left() -> None:
    assert not {f.card.rule_key for f in CARDS if f.has_placeholder}
    placeholder = "<<PASTE THE EXACT OFFICIAL TEXT OF (b) FROM leginfo.legislature.ca.gov>>"
    assert (
        verify(placeholder, "any section text at all, long enough to hold a quote").verification == "mismatch"
    )


def test_pasted_quotes_record_their_official_source() -> None:
    for f in CARDS:
        if f.card.rule_key not in PASTED_CARDS:
            continue
        sources = {s["section_ref"]: s for s in f.review["quote_sources"]}
        assert set(sources) == {c.section_ref for c in f.card.citations}, f.card.rule_key
        for c in f.card.citations:
            s = sources[c.section_ref]
            number = c.document_external_id.split("-", 1)[1]
            assert s["source_url"] == (
                "https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CIV&sectionNum="
                + number
            )
            assert s["fetched_at"].startswith("2026-") and len(s["content_sha256"]) == 64
            assert len(c.quote.split()) >= 8


def test_gold_quotes_match_the_stored_official_text() -> None:
    """Every filled-in quote is found word for word in the leginfo text stored in data/regwatch_seed."""
    seed = gold.DATA / "regwatch_seed"
    manifest = yaml.safe_load((seed / "manifest.yaml").read_text(encoding="utf-8"))
    entries = manifest["documents"] if isinstance(manifest, dict) else manifest
    files = {e["external_id"]: seed / e["file"] for e in entries}
    verified = 0
    for f in CARDS:
        for c in f.card.citations:
            if f.card.is_policy or "<<PASTE" in c.quote:
                continue
            number = c.document_external_id.split("-", 1)[1]
            text = extract(
                files[c.document_external_id].read_bytes(),
                "text/html",
                kind="leginfo_section",
                section=number,
            )
            found = {s.ref: s.text(text) for s in split_ca_section(number, text)}
            r = verify(c.quote, found.get(c.section_ref))
            assert r.verification == "verified", (f.card.rule_key, c.section_ref, r.reason)
            verified += 1
    assert verified == 15  # the five once-<<PASTE>> quotes included


# --- the policy document -------------------------------------------------------------------------


def policy_sections() -> dict[str, str]:
    text = extract(gold.POLICY_FILE.read_bytes(), "text/markdown")
    return {s.ref: s.text(text) for s in split_policy(text)}


def test_policy_document_copies_are_identical_and_labelled() -> None:
    doc = REPO / "docs" / "policies" / "DEALTRACE_POLICY_v1.md"
    if doc.exists():  # the backend image carries only backend/data
        assert doc.read_bytes() == gold.POLICY_FILE.read_bytes()
    text = gold.POLICY_FILE.read_text(encoding="utf-8")
    assert "Internal best-practice policy " + chr(0x2013) + " not law" in text
    assert "fraud" not in text.lower()


def test_policy_sections_and_every_policy_quote_verifies() -> None:
    sections = policy_sections()
    assert sorted(sections) == [f"§{n}" for n in range(1, 9)]
    for f in CARDS:
        if not f.card.is_policy:
            continue
        for c in f.card.citations:
            assert c.document_external_id == "DT-POLICY-v1"
            r = verify(c.quote, sections.get(c.section_ref))
            assert r.verification == "verified", (f.card.rule_key, c.section_ref, r.reason)


# --- the hero deal across all 17 cards --------------------------------------------------------------


def test_hero_findings_across_both_lanes() -> None:
    events = [ProjectorEvent(i, t, catalog.normalise(t, p), at, f"ev-{i}")
              for i, (t, p, at) in enumerate(hero_events(), start=1)]  # fmt: skip
    ctx, facts = deal_context.build(events)
    fired = set()
    for f in CARDS:
        ctx.params = params_of(f.card)
        if evaluate_card(f.card, ctx, facts).result == "fire":
            fired.add(f.card.rule_key)
    # DATA.md F-2291 late add-on, F-2292 payment masking (both lanes), F-2293 warranty overlap, F-2294 missing reason.
    assert fired == {"DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED", "DT.POLICY.PAYMENT_MASKING", "CA.CARS.LOWER_PAYMENT_WARNING",
                     "DT.POLICY.VSC_WARRANTY_OVERLAP", "DT.POLICY.RATE_CHANGE_NO_REASON"}  # fmt: skip
    assert ctx.computed["v1_monthly_payment"] == "566.40"
    assert ctx.computed["total_of_payments_change_since_v1"] == "5418.96"


# --- builder and data details ----------------------------------------------------------------------


def test_fixture_builder_is_deterministic_and_catalog_valid() -> None:
    spec = {"vehicle": {"condition": "used"}, "products": [{"type": "VSC", "stage": "after_terms"}]}
    a, b = fixtures.build(spec), fixtures.build(spec)
    assert [(e.event_type, e.payload, e.occurred_at) for e in a] == [
        (e.event_type, e.payload, e.occurred_at) for e in b
    ]
    types = [e.event_type for e in a]
    assert types.index("TERMS_ACCEPTED") < types.index("PRODUCT_ADDED") < types.index("CONTRACT_SIGNED")
    assert "three_day_cancel_notice" in [e.payload.get("doc_type") for e in a]
    signed = a[-1].payload["final_terms"]
    assert signed is not None and signed["term_months"] == 60


def test_ltv_fixture_sets_the_down_payment() -> None:
    events = fixtures.build({"ltv": "0.70", "products": [{"type": "GAP", "price": "900.00"}]})
    ctx, _ = deal_context.build(events)
    assert Decimal(ctx.computed["amount_financed"]) == Decimal("21000.00")


def test_new_vehicle_history_is_clean_not_unknown() -> None:
    state = replay(fixtures.build({}))[-1].state
    assert state["vehicle"]["history"] == {
        "prior_crash": False,
        "prior_flood": False,
        "prior_mechanical_issue": False,
    }


def test_warranty_left_as_recorded_without_in_service_date() -> None:
    v = {
        "condition": "used",
        "odometer": 30000,
        "manufacturer_warranty": {"months": 10, "miles": 6000, "in_service_date": None},
    }
    assert deal_context.warranty_left(v, date(2026, 10, 20)) == deal_context.WarrantyLeft(10, 6000)


def test_vsc_start_month_sets_the_overlap() -> None:
    events = fixtures.build(
        {"products": [{"type": "VSC", "term_months": 72, "coverage": {"starts_after_months": 12}}]}
    )
    ctx, _ = deal_context.build(events)
    sim = ctx.benefit("vsc")
    assert sim is not None and (
        sim["overlap_months"],
        sim["assumptions"]["contract_starts_after_months"],
    ) == (24, 12)


def test_dotted_where_matches_nested_payload() -> None:
    events = fixtures.build({"products": [{"type": "VSC", "consent": "verbal_only"}]})
    ctx, _ = deal_context.build(events)
    node = cs.RuleCard.model_validate({**CARDS[0].raw, "check": {
        "op": "event_present", "event": {"type": "PRODUCT_ADDED", "where": {"consent.method": "verbal_only"}}}}).check  # fmt: skip
    assert evaluate(node, ctx).result is True


def _row(issue: str, result: str = "fire") -> dict[str, object]:
    return {"kind": "planted", "issue_type": issue, "label_id": "L1", "batch_id": "b", "deal_number": "DT-1",
            "expected_result": result, "planted_seq": 9, "planted_event_type": "TERM_CHANGED",
            "exposure_usd": Decimal("1413.71"), "fi_manager_ref": "FM-02"}  # fmt: skip


def test_secondary_labels_follow_the_primary() -> None:
    rows = secondary_rows([_row("payment_masking"), _row("rate_after_approval"), _row("late_add_on")])
    assert sorted((r["issue_type"], r["expected_rule_key"]) for r in rows) == [
        ("missing_reason", "DT.POLICY.RATE_CHANGE_NO_REASON"),
        ("missing_reason", "DT.POLICY.RATE_CHANGE_NO_REASON"),
        ("payment_masking", "DT.POLICY.PAYMENT_MASKING"),
    ]
    assert all(r["kind"] == "secondary" and r["expected_result"] == "fire" for r in rows)
    out_of_scope = secondary_rows([_row("payment_masking", "not_applicable")])
    assert {r["expected_result"] for r in out_of_scope} == {"not_applicable"}
