"""Event store against real Postgres (spec 14.2 "Event store" row): the hero deal, idempotent retries,
20 parallel appends to one deal, tamper detection at the exact seq, rebuild-projections and checkpoints."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer

from app.core.config import get_settings
from app.core.db import new_id
from tests.fixtures.hero import hero_events
from tests.integration.conftest import role_url

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]


@pytest.fixture(scope="module")
def tenant(engines: Engines, migrated: PostgresContainer) -> Iterator[dict[str, Any]]:
    ids = {"group": new_id(), "dealer": new_id()}
    with engines("owner").begin() as c:
        c.execute(
            text("INSERT INTO dealer_groups (id, name) VALUES (:g, 'Harborline Auto Group (store)')"),
            {"g": ids["group"]},
        )
        c.execute(
            text(
                "INSERT INTO dealers (id, dealer_group_id, name, city, state_code) VALUES (:d, :g, 'Harborline Motors San Jose (store)', 'San Jose', 'CA')"
            ),
            {"d": ids["dealer"], "g": ids["group"]},
        )
    os.environ["DATABASE_URL"] = role_url(migrated, "app")
    get_settings.cache_clear()
    yield ids
    from app.core import db

    db._async_engines.clear()
    get_settings.cache_clear()


def _new_event(t: str, p: dict[str, Any], at: datetime, key: str) -> Any:
    from app.events.store import NewEvent

    return NewEvent(deal_number=p.get("deal_number", "DT-10482") if t == "DEAL_CREATED" else "DT-10482",
                    event_type=t, payload=p, actor_type="dms", actor_id="SP-05", source="test", idempotency_key=key,
                    occurred_at=at)  # fmt: skip


async def _append_all(group: UUID, events: list[Any]) -> list[Any]:
    from app.core.db import tenant_session
    from app.events.store import append

    results = []
    for ev in events:
        async with tenant_session(group) as s:
            results.append(await append(s, group, ev))
    return results


def test_hero_deal_through_the_store(tenant: dict[str, Any], engines: Engines) -> None:
    events = [
        _new_event(t, p, at, f"hero-{i}")
        for i, (t, p, at) in enumerate(hero_events(str(tenant["dealer"])), 1)
    ]
    results = asyncio.run(_append_all(tenant["group"], events))
    assert [r.event.seq for r in results] == list(range(1, 26))
    with engines("owner").connect() as c:
        rows = c.execute(
            text("""SELECT version_no, computed->>'monthly_payment' AS pmt FROM deal_versions v
                                 JOIN deals d ON d.id = v.deal_id WHERE d.deal_number = 'DT-10482'
                                   AND d.dealer_group_id = :g ORDER BY seq"""),
            {"g": tenant["group"]},
        ).all()
        last = {r.version_no: r.pmt for r in rows}
        assert [last[1], last[2], last[3]] == ["566.40", "633.15", "547.26"]
        cur = c.execute(
            text(
                "SELECT status, monthly_payment, total_of_payments, last_seq FROM deal_current dc "
                "JOIN deals d ON d.id = dc.deal_id WHERE d.dealer_group_id = :g"
            ),
            {"g": tenant["group"]},
        ).one()
        assert (cur.status, str(cur.monthly_payment), str(cur.total_of_payments), cur.last_seq) == (
            "contracted",
            "547.26",
            "39402.96",
            25,
        )
        assert (
            c.execute(
                text("SELECT count(*) FROM outbox WHERE dealer_group_id = :g"), {"g": tenant["group"]}
            ).scalar()
            == 25
        )


def test_idempotent_retry_returns_the_same_event(tenant: dict[str, Any]) -> None:
    t, p, at = hero_events(str(tenant["dealer"]))[1]
    retry = _new_event(t, p, at, "hero-2")
    result = asyncio.run(_append_all(tenant["group"], [retry]))[0]
    assert result.created is False and result.event.seq == 2


def test_twenty_parallel_appends_keep_one_chain(tenant: dict[str, Any], engines: Engines) -> None:
    from app.core.db import tenant_session
    from app.events.store import append

    group = tenant["group"]
    create = _new_event("DEAL_CREATED", {"dealer_id": str(tenant["dealer"]), "deal_number": "DT-20001",
                                          "channel": "showroom", "salesperson_ref": "SP-01"},
                        datetime(2026, 11, 1, tzinfo=UTC), "par-0")  # fmt: skip
    asyncio.run(_append_all(group, [create]))

    async def one(i: int) -> None:
        from app.events.store import NewEvent

        ev = NewEvent(deal_number="DT-20001", event_type="NOTE_ADDED", payload={"reason_code": "test", "text": f"n{i}"},
                      actor_type="user", actor_id="u", source="test", idempotency_key=f"par-{i}",
                      occurred_at=datetime(2026, 11, 1, tzinfo=UTC) + timedelta(seconds=i))  # fmt: skip
        async with tenant_session(group) as s:
            await append(s, group, ev)

    async def run() -> None:
        await asyncio.gather(*(one(i) for i in range(1, 20)))

    asyncio.run(run())
    with Session(engines("owner")) as s:
        from app.events.integrity import verify_deal_sync

        deal_id = s.execute(text("SELECT id FROM deals WHERE deal_number = 'DT-20001' AND dealer_group_id = :g"),
                            {"g": group}).scalar_one()  # fmt: skip
        seqs = list(
            s.execute(
                text("SELECT seq FROM deal_events WHERE deal_id = :d ORDER BY seq"), {"d": deal_id}
            ).scalars()
        )
        assert seqs == list(range(1, 21))
        assert verify_deal_sync(s, deal_id).status == "verified"


def test_tamper_is_reported_at_the_exact_seq(
    tenant: dict[str, Any], migrated: PostgresContainer, engines: Engines
) -> None:
    from sqlalchemy import create_engine

    from app.events.integrity import verify_deal_sync

    su = create_engine(role_url(migrated, "superuser"))
    with (
        su.begin() as c
    ):  # the tamper demo: a superuser disables the trigger, edits one payload, re-enables it
        deal_id = c.execute(text("SELECT id FROM deals WHERE deal_number = 'DT-10482' AND dealer_group_id = :g"),
                            {"g": tenant["group"]}).scalar_one()  # fmt: skip
        c.execute(text("ALTER TABLE deal_events DISABLE TRIGGER trg_deal_events_append_only"))
        c.execute(
            text("""UPDATE deal_events SET payload = jsonb_set(payload, '{vehicle_price}', '"33000.00"')
                          WHERE deal_id = :d AND seq = 5"""),
            {"d": deal_id},
        )
        c.execute(text("ALTER TABLE deal_events ENABLE TRIGGER trg_deal_events_append_only"))
    with Session(engines("owner")) as s:
        result = verify_deal_sync(s, deal_id)
    assert result.status == "broken" and result.first_bad_seq == 5
    with (
        su.begin() as c
    ):  # put the original payload back, as the tamper demo does, so later checks see clean data
        c.execute(text("ALTER TABLE deal_events DISABLE TRIGGER trg_deal_events_append_only"))
        c.execute(text("""UPDATE deal_events SET payload = jsonb_set(payload, '{vehicle_price}', '"34000.00"')
                          WHERE deal_id = :d AND seq = 5"""), {"d": deal_id})  # fmt: skip
        c.execute(text("ALTER TABLE deal_events ENABLE TRIGGER trg_deal_events_append_only"))
    su.dispose()


def test_rebuild_projections_reproduces_the_tables(engines: Engines) -> None:
    from app.events.rebuild import rebuild

    with Session(engines("owner")) as s, s.begin():
        report = rebuild(s, check_only=True)
    assert report.deals >= 2 and report.mismatches == []


def test_checkpoint_written_and_verified(tenant: dict[str, Any], engines: Engines) -> None:
    from app.events.checkpoints import verify_latest, write_checkpoint

    with Session(engines("app")) as s, s.begin():
        s.execute(text("SELECT set_config('app.dealer_group_id', :g, true)"), {"g": str(tenant["group"])})
        cp = write_checkpoint(s, tenant["group"])
        assert cp is not None and cp.deal_count == 2
        assert write_checkpoint(s, tenant["group"]) is None  # nothing new
        check = verify_latest(s, tenant["group"])
    # deal DT-10482 was tampered with above, but the checkpoint was taken afterwards over stored hashes
    assert check.valid
