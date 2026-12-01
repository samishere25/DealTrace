"""Phase 4 through the API: ingest the hero deal with an API key, then read it as Priya and Jordan.
Needs Docker (Postgres + Redis containers)."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import Engine
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from app.core.cache import get_redis
from app.core.config import get_settings
from app.dms_sim import scenarios
from tests.integration.conftest import role_url

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]
KEY = "dt_integration_ingest_key_0123456789abcdef"
PW = "integration-demo-password"


@pytest.fixture(scope="module")
def api(migrated: PostgresContainer, engines: Engines) -> Iterator[TestClient]:
    with RedisContainer("redis:7-alpine") as r:
        url = f"redis://{r.get_container_host_ip()}:{r.get_exposed_port(6379)}/0"
        os.environ.update({
            "DATABASE_URL": role_url(migrated, "app"), "DATABASE_URL_OWNER": role_url(migrated, "owner"),
            "DATABASE_URL_SIM": role_url(migrated, "sim"), "JWT_SECRET": "integration-secret-0123456789abcdef0123",
            "REDIS_URL": url, "INGEST_API_KEY": KEY, "DEMO_PASSWORD": PW,
        })  # fmt: skip
        get_settings.cache_clear()
        from app.core import db
        from app.dms_sim.seed import ensure_tenant
        from app.main import create_app

        tenant = ensure_tenant(get_settings())
        app = create_app()
        redis = Redis.from_url(url, decode_responses=True)
        app.dependency_overrides[get_redis] = lambda: redis
        with TestClient(app) as c:
            c.headers.update({"x-tenant-dealer": tenant.dealer_ids["HM-SJ"]})
            yield c
        db._async_engines.clear()
        db._sync_engines.clear()
        get_settings.cache_clear()


def _hero_batch(dealer_id: str) -> list[dict[str, Any]]:
    sc = scenarios.load("dt_10482", dealer_id=dealer_id)
    return [{"deal_number": sc.deal_number, "event_type": e.event_type, "payload": e.payload,
             "occurred_at": e.occurred_at.isoformat(), "actor_id": e.actor_id, "idempotency_key": e.idempotency_key,
             "source": sc.source} for e in sc.events]  # fmt: skip


def _token(api: TestClient, email: str) -> dict[str, str]:
    r = api.post("/api/v1/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_ingest_hero_and_read_it(api: TestClient) -> None:
    events = _hero_batch(api.headers["x-tenant-dealer"])
    r = api.post("/api/v1/ingest/events", json={"events": events}, headers={"X-API-Key": KEY})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 23 and r.json()["errors"] == 0
    again = api.post("/api/v1/ingest/events", json={"events": events}, headers={"X-API-Key": KEY}).json()
    assert again["duplicates"] == 23 and again["created"] == 0

    priya = _token(api, "priya.shah@harborline.example")
    deal = api.get("/api/v1/deals/DT-10482", headers=priya).json()
    assert [v["monthly_payment"] for v in deal["versions"]] == [566.40, 633.15, 547.26]
    assert deal["versions"][-1]["total_of_payments"] == 39402.96
    assert deal["customer_exposure"] == 5418.96
    timeline = api.get("/api/v1/deals/DT-10482/events", headers=priya).json()
    assert len(timeline) == 23 and timeline[0]["prev_hash"] == "0" * 64
    integrity = api.get("/api/v1/deals/DT-10482/integrity", headers=priya).json()
    assert integrity["status"] == "verified" and integrity["checked"] == 23
    listing = api.get("/api/v1/deals", headers=priya, params={"q": "RAV4"}).json()
    assert [d["id"] for d in listing["items"]] == ["DT-10482"]


def test_ingest_rejects_bad_events_individually(api: TestClient) -> None:
    bad = {"deal_number": "DT-55555", "event_type": "PRICE_QUOTED", "payload": {"vehicle_price": 1.5},
           "occurred_at": "2026-11-01T10:00:00Z", "actor_id": "SP-01", "idempotency_key": "bad-1"}  # fmt: skip
    r = api.post("/api/v1/ingest/events", json={"events": [bad]}, headers={"X-API-Key": KEY}).json()
    assert r["errors"] == 1 and r["results"][0]["status"] == "error"
    assert api.post("/api/v1/ingest/events", json={"events": [bad]}).status_code == 401


def test_fi_manager_sees_only_their_rooftop(api: TestClient) -> None:
    jordan = _token(api, "jordan.lee@harborline.example")
    assert api.get("/api/v1/deals/DT-10482", headers=jordan).status_code == 200  # San Jose deal
    marcus = _token(api, "marcus.reed@harborline.example")
    assert api.get("/api/v1/deals/DT-99999", headers=marcus).status_code == 404
