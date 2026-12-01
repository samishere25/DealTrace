"""Event catalog, envelope hashing (vectors), projector, chain integrity and Merkle checkpoints."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.events import catalog
from app.events.checkpoints import chain_root, merkle_root
from app.events.hashing import Envelope
from app.events.integrity import verify_events
from app.events.models import EVENT_TYPES, GENESIS_HASH, DealEvent
from app.events.projector import ProjectorEvent, apply, empty_state, replay
from tests.fixtures.hero import hero_events

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# --- catalog ---------------------------------------------------------------------------------------


def test_catalog_matches_database_check_list() -> None:
    assert catalog.EVENT_TYPES == EVENT_TYPES
    assert len(EVENT_TYPES) == 26


def test_money_and_rates_become_fixed_strings() -> None:
    out = catalog.normalise("FINANCE_TERMS_PROPOSED", {"apr": "7.9", "term_months": 60, "down_payment": 6000})
    assert out == {"apr": "7.900", "term_months": 60, "down_payment": "6000.00", "lender_ref": None}


@pytest.mark.parametrize(
    ("event_type", "payload"),
    [
        ("FINANCE_TERMS_PROPOSED", {"apr": 7.9, "term_months": 60, "down_payment": "6000.00"}),  # float rate
        ("PRICE_QUOTED", {"vehicle_price": 34000.5, "total_price": "34000.50"}),  # float money
        ("PRICE_QUOTED", {"vehicle_price": "34000.555", "total_price": "1"}),  # 3 decimals of money
        ("RATE_CHANGED", {"from": "6.6255", "to": "7.000"}),  # 4 decimals of rate
        ("CUSTOMER_ATTACHED", {"customer_initials": "Maria", "state_code": "CA"}),  # a name, not initials
        ("NOTE_ADDED", {"reason_code": "x", "text": "x" * 501}),
        ("DEAL_UNWOUND", {"reason_code": "x", "extra": 1}),  # unknown field
        ("PRODUCT_ADDED", {"product_id": "P1", "product_type": "WIDGET", "provider": "X", "price": "1.00"}),
    ],
)
def test_invalid_payloads_are_refused(event_type: str, payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        catalog.parse_payload(event_type, payload)


def test_change_events_use_from_and_to() -> None:
    out = catalog.normalise("TERM_CHANGED", {"from": 60, "to": 72})
    assert out == {"from": 60, "to": 72, "reason_code": None}


def test_unknown_event_type() -> None:
    with pytest.raises(catalog.UnknownEventType):
        catalog.parse_payload("PRICE_GUESSED", {})


def test_hero_fixture_is_valid_catalog_data() -> None:
    for event_type, payload, _ in hero_events():
        catalog.normalise(event_type, payload)


# --- hashing ---------------------------------------------------------------------------------------


def test_hash_vectors() -> None:
    data = json.loads((FIXTURES / "hash_vectors.json").read_text())
    assert len(data["vectors"]) == 5
    for v in data["vectors"]:
        e = v["envelope"]
        env = Envelope(
            deal_id=UUID(e["deal_id"]), seq=e["seq"], event_type=e["event_type"], schema_version=e["schema_version"],
            occurred_at=_ts(e["occurred_at"]), recorded_at=_ts(e["recorded_at"]), actor_type=e["actor_type"],
            actor_id=e["actor_id"], source=e["source"], payload=e["payload"], prev_hash=e["prev_hash"],
        )  # fmt: skip
        assert env.hash() == v["hash"], v["name"]


def test_seq_one_must_link_to_genesis() -> None:
    env = Envelope(
        UUID(int=1), 1, "DEAL_CREATED", 1, datetime.now(UTC), datetime.now(UTC), "dms", "x", "s", {}, "a" * 64
    )
    with pytest.raises(ValueError, match="genesis"):
        env.hash()


# --- projector -------------------------------------------------------------------------------------


def _hero_projections() -> list[Any]:
    events = [
        ProjectorEvent(i, t, catalog.normalise(t, p), at)
        for i, (t, p, at) in enumerate(hero_events(), start=1)
    ]
    return replay(events)


def test_hero_material_versions_match_the_frontend() -> None:
    projections = _hero_projections()
    last_of_version: dict[int, Any] = {}
    for p in projections:
        last_of_version[p.version_no] = p
    assert sorted(last_of_version) == [0, 1, 2, 3]
    assert [last_of_version[v].computed["monthly_payment"] for v in (1, 2, 3)] == [
        "566.40",
        "633.15",
        "547.26",
    ]
    assert [last_of_version[v].computed["total_of_payments"] for v in (1, 2, 3)] == [
        "33984.00", "37989.25", "39402.96",
    ]  # fmt: skip
    assert last_of_version[3].computed["amount_financed"] == "31300.00"
    assert last_of_version[3].computed["ltv"] == "0.9206"


def test_hero_status_and_anchors() -> None:
    final = _hero_projections()[-1].state
    assert final["status"] == "contracted"
    assert final["price_accepted"]["seq"] == 5
    assert final["terms_accepted"]["seq"] == 12
    assert sorted(final["products"]) == ["P-900001", "P-900002"]
    assert final["products"]["P-900001"]["added_seq"] == 14
    assert [d["product_type"] for d in final["declined"]] == [
        "APPEARANCE",
        "MAINTENANCE",
        "TIRE_WHEEL",
        "THEFT",
    ]
    assert final["last_seq"] == 25


def test_apply_never_mutates_its_input() -> None:
    state = empty_state()
    snapshot = json.dumps(state, sort_keys=True)
    apply(
        state,
        ProjectorEvent(1, "DEAL_CREATED", catalog.normalise(*hero_events()[0][:2]), hero_events()[0][2]),
    )
    assert json.dumps(state, sort_keys=True) == snapshot


def test_removing_a_product_lowers_the_payment_and_opens_a_version() -> None:
    projections = _hero_projections()
    state = projections[-1].state
    removed = apply(state, ProjectorEvent(26, "PRODUCT_REMOVED", {"product_id": "P-900001", "reason_code": "customer_request"},
                                          datetime(2026, 10, 20, 18, 30, tzinfo=UTC)))  # fmt: skip
    assert removed.version_no == 4
    assert Decimal(removed.computed["amount_financed"] or "0") == Decimal("30400.00")
    assert "P-900001" in removed.state["removed_products"]


def test_tax_rate_is_part_of_state() -> None:
    p = replay([ProjectorEvent(1, "PRICE_QUOTED", {"vehicle_price": "30000.00", "fees": [], "total_price": "33000.00"},
                               datetime(2026, 10, 1, tzinfo=UTC))], Decimal("10.000"))  # fmt: skip
    assert p[0].state["tax_rate"] == "10.000"
    assert p[0].computed["sales_tax"] == "3000.00"
    assert p[0].version_no == 0  # quoting, not yet agreed


# --- integrity -------------------------------------------------------------------------------------


def _chain() -> list[DealEvent]:
    deal_id = UUID("0193a000-0000-7000-8000-00000000a001")
    rows: list[DealEvent] = []
    prev = GENESIS_HASH
    for seq, (t, p, at) in enumerate(hero_events()[:6], start=1):
        payload = catalog.normalise(t, p)
        env = Envelope(deal_id, seq, t, 1, at, at, "dms", "SP-05", "dms_simulator", payload, prev)
        row = DealEvent(
            deal_id=deal_id, seq=seq, event_type=t, schema_version=1, payload=payload, actor_type="dms",
            actor_id="SP-05", source="dms_simulator", occurred_at=at, recorded_at=at, prev_hash=prev, hash=env.hash(),
        )  # fmt: skip
        rows.append(row)
        prev = row.hash
    return rows


def test_intact_chain_verifies() -> None:
    result = verify_events(_chain())
    assert result.status == "verified" and result.checked == 6


def test_tampered_payload_names_the_exact_seq() -> None:
    rows = _chain()
    rows[3].payload = {**rows[3].payload, "vehicle_price": "33000.00"}  # seq 4
    result = verify_events(rows)
    assert result.status == "broken" and result.first_bad_seq == 4
    assert result.stored_hash == rows[3].hash and result.expected_hash != rows[3].hash


def test_missing_event_is_reported() -> None:
    rows = _chain()
    del rows[2]
    result = verify_events(rows)
    assert result.status == "broken" and result.first_bad_seq == 3


# --- merkle ----------------------------------------------------------------------------------------


def test_merkle_root_rules() -> None:
    import hashlib

    a, b, c = "a" * 64, "b" * 64, "c" * 64

    def h(s: str) -> str:
        return hashlib.sha256(s.encode()).hexdigest()

    assert merkle_root([]) == GENESIS_HASH
    assert merkle_root([a]) == a
    assert merkle_root([a, b]) == h(a + b)
    assert merkle_root([a, b, c]) == h(h(a + b) + h(c + c))  # odd leaf paired with itself
    assert chain_root(None, a) == h(GENESIS_HASH + a)
