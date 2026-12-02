"""Ported DMS simulator and the deal views: catalog-valid events, projector replay, hero deal in frontend shape."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.dms_sim import batch, reference, scenarios
from app.dms_sim.generator import R, initials3, jp
from app.events.catalog import normalise
from app.events.projector import ProjectorEvent, replay
from app.events.schemas import deal_status_label
from app.events.views import EventRow, VersionRow, build_deal, build_versions, event_out

BACKEND = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def tables() -> dict[str, Any]:
    cfg = reference.load_cfg(BACKEND)
    return dict(batch.build(cfg, "unit", 42, 60, 20000, True))


def test_every_generated_event_is_catalog_valid_and_replays(tables: dict[str, Any]) -> None:
    by_deal: dict[str, list[ProjectorEvent]] = {}
    for row in tables["events"].itertuples():
        payload = normalise(row.event_type, json.loads(row.payload_json))  # raises on any off-catalog payload
        at = datetime.fromisoformat(row.occurred_at.replace("Z", "+00:00"))
        by_deal.setdefault(row.deal_number, []).append(
            ProjectorEvent(int(row.seq), row.event_type, payload, at)
        )
    assert len(by_deal) == 60
    for events in by_deal.values():
        assert [e.seq for e in events] == list(range(1, len(events) + 1))
        final = replay(events)[-1]
        assert final.state["status"] in ("contracted", "cancelled", "unwound")


def test_events_are_posted_as_the_dms(tables: dict[str, Any]) -> None:
    ev = tables["events"]
    assert set(ev.actor_type) == {"dms"}
    assert set(ev.source) == {"dms_simulator"}
    assert ev.idempotency_key.is_unique


def test_answer_key_has_all_three_kinds(tables: dict[str, Any]) -> None:
    labels = tables["labels"]
    assert set(labels.kind) <= {"planted", "hard_negative", "noise", "secondary"}
    hero = labels[labels.deal_number == "DT-10482"]
    assert set(hero[hero.kind == "planted"].issue_type) == {
        "late_add_on",
        "payment_masking",
        "warranty_overlap",
    }
    # The masking term change has no reason code: DATA.md's F-2294, plus the policy masking check.
    secondary = hero[hero.kind == "secondary"]
    assert set(secondary.expected_rule_key) == {
        "DT.POLICY.PAYMENT_MASKING",
        "DT.POLICY.RATE_CHANGE_NO_REASON",
    }
    assert set(hero[hero.kind == "planted"].expected_rule_key) == {
        "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED",
        "CA.CARS.LOWER_PAYMENT_WARNING",
        "DT.POLICY.VSC_WARRANTY_OVERLAP",
    }  # law lane for masking (lower-payment warning), policy lane for the other two


def test_dates_fall_in_the_new_window(tables: dict[str, Any]) -> None:
    created = tables["deals"].deal_created_at.str[:10]
    assert created.min() >= "2026-08-31" and created.max() <= "2026-12-01"


def test_helpers_never_emit_floats() -> None:
    assert R(7.9) == "7.900" and R(Decimal("6.625")) == "6.625"
    assert initials3("M.A.") == "MA"
    with pytest.raises(TypeError, match="float"):
        jp({"apr": 7.9})


# --- hero deal in the frontend shape ---------------------------------------------------------------


def _hero() -> tuple[list[EventRow], list[VersionRow]]:
    sc = scenarios.load("dt_10482", dealer_id="0193a000-0000-7000-8000-0000000000d1")
    events = [EventRow(f"e{e.seq}", e.seq, e.event_type, e.occurred_at, e.actor_id, e.payload, "a" * 64, "0" * 64)
              for e in sc.events]  # fmt: skip
    projections = replay([ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at) for e in sc.events])
    rows = [
        VersionRow(i, p.version_no, p.state, dict(p.computed)) for i, p in enumerate(projections, start=1)
    ]
    return events, rows


def test_hero_versions_and_deal_shape() -> None:
    events, rows = _hero()
    versions = build_versions(rows, {e.seq: e for e in events})
    assert [(v.version, str(v.monthly_payment), str(v.total_of_payments)) for v in versions] == [
        (1, "566.40", "33984.00"), (2, "633.15", "37989.25"), (3, "547.26", "39402.96"),
    ]  # fmt: skip
    assert [p.code for p in versions[1].products] == ["GAP", "VSC"]
    assert versions[1].label == "Products changed" and versions[2].label == "Term changed"
    deal = build_deal(
        deal_number="DT-10482", dealer_id="d1", customer_initials="MA", status="contracted", open_findings=4,
        priority_score=Decimal("87"), refund_exposure=Decimal("3300.00"), state=rows[-1].state,
        versions=versions, events=events,
    )  # fmt: skip
    body = deal.model_dump(mode="json")
    assert body["customer_exposure"] == 5418.96  # 39,402.96 - 33,984.00 (DATA.md)
    assert body["refund_exposure"] == 3300.0 and body["risk_score"] == 87.0
    assert body["status"] == "In review" and body["current_version"] == 3
    assert (
        body["fi_manager_id"] == "FM-02" and body["salesperson_id"] == "SP-05" and body["lender_id"] == "PCCU"
    )
    assert body["customer_display"] == "M. A."
    assert body["vehicle"]["factory_warranty_months"] == 36 and body["vehicle"]["msrp"] == 35900.0


def test_event_mapping_for_the_timeline() -> None:
    events, rows = _hero()
    version_at = {r.seq: r.version_no for r in rows}
    out = [event_out(e, "DT-10482", version_at[e.seq]) for e in events]
    types = Counter(o.type for o in out)
    assert types["PRICE_AGREED"] == 1 and types["CREDIT_APPROVED"] == 1 and types["PRODUCT_ADDED"] == 2
    term = next(o for o in out if o.event_type == "TERM_CHANGED")
    assert (term.field, term.old_value, term.new_value, term.version_after) == ("term_months", "60", "72", 3)
    assert term.reason is None  # the missing change reason the rules will flag


@pytest.mark.parametrize(
    ("status", "open_findings", "label"),
    [("contracted", 0, "Ready to fund"), ("contracted", 2, "In review"), ("in_finance", 0, "In review"),
     ("unwound", 3, "On hold"), ("cancelled", 0, "On hold")],
)  # fmt: skip
def test_deal_status_labels(status: str, open_findings: int, label: str) -> None:
    assert deal_status_label(status, open_findings) == label
