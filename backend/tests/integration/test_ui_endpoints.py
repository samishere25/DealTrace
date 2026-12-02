"""Phase 11 endpoints the frontend reads once its mocks are gone: lenders, one rule, the impact check, deal activity
with hashes, public ids in the audit log, search links and rule versions with the cited law text. Needs Docker."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from app.auth.models import User
from app.core.cache import get_redis
from app.core.config import get_settings
from app.core.db import new_id
from app.dms_sim import scenarios
from app.regwatch.models import LegalDocument
from app.regwatch.replay import load_seed
from app.rules.load_gold import load
from tests.integration.conftest import role_url

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]
KEY = "dt_integration_ingest_key_0123456789abcdef"
PW = "integration-demo-password"
UUID_LEN = 36


def _store(key: str, data: bytes, mime: str) -> None:
    return None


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
            sc = scenarios.load("dt_10482", dealer_id=tenant.dealer_ids["HM-SJ"])
            events = [{"deal_number": sc.deal_number, "event_type": e.event_type, "payload": e.payload,
                       "occurred_at": e.occurred_at.isoformat(), "actor_id": e.actor_id,
                       "idempotency_key": e.idempotency_key, "source": sc.source} for e in sc.events]  # fmt: skip
            assert (
                c.post(
                    "/api/v1/ingest/events", json={"events": events}, headers={"X-API-Key": KEY}
                ).status_code
                == 200
            )
            # The gold cards and their impact replay (shared database: another module may have loaded them already).
            with Session(engines("owner")) as s, s.begin():
                if (
                    s.execute(select(LegalDocument).where(LegalDocument.external_id == "CIV-1784.42")).first()
                    is None
                ):
                    load_seed(s, store=_store, embedder=None)
                user = User(
                    id=new_id(),
                    email=f"ui.loader.{new_id()}@harborline.example",
                    password_hash="x",
                    display_name="UI Loader",
                )
                s.add(user)
                s.flush()
                load(s, loaded_by=user.id, store=_store, replay_deals=True)
            yield c
        db._async_engines.clear()
        db._sync_engines.clear()
        get_settings.cache_clear()


@pytest.fixture(scope="module")
def priya(api: TestClient) -> dict[str, str]:
    r = api.post("/api/v1/auth/login", json={"email": "priya.shah@harborline.example", "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_lenders_and_one_rule(api: TestClient, priya: dict[str, str]) -> None:
    lenders = api.get("/api/v1/lenders", headers=priya).json()
    assert {"id": "PCCU", "name": "Pacific Crest Credit Union"} in lenders and len(lenders) == 3
    rule = api.get("/api/v1/rules/DT.POLICY.PAYMENT_MASKING", headers=priya)
    assert rule.status_code == 200, rule.text
    assert rule.json()["lane"] == "policy" and rule.json()["id"] == "DT.POLICY.PAYMENT_MASKING"
    assert api.get("/api/v1/rules/CA.NO.SUCH_RULE", headers=priya).status_code == 404


def test_impact_check_adds_up(api: TestClient, priya: dict[str, str]) -> None:
    path = "/api/v1/rules/DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED/impact-check"
    off = api.post(path, headers=priya, json={"type": "disable"})
    assert off.status_code == 200, off.text
    body: dict[str, Any] = off.json()
    # Replay rows are tenant rows: when another module loaded the cards first, this group may have none yet.
    assert body["basis"] == "replay" and body["scanned_deals"] >= body["affected_deals"] >= 0
    assert body["affected_deals"] == sum(r["deals"] for r in body["by_rooftop"])
    assert body["affected_dealers"] == len(body["by_rooftop"])
    assert (
        round(sum(r["refund_exposure"] for r in body["by_rooftop"]), 2) == body["estimated_refund_exposure"]
    )
    assert len(body["sample_deals"]) <= 6

    later = api.post(
        path, headers=priya, json={"type": "effective_date", "effective_date": "2099-01-01"}
    ).json()
    assert later["affected_deals"] == 0 and later["by_rooftop"] == []
    stricter = api.post(path, headers=priya, json={"type": "threshold", "threshold_pct": 20}).json()
    assert stricter["basis"] == "estimate" and stricter["affected_deals"] >= body["affected_deals"]
    assert api.post(path, headers=priya, json={"type": "effective_date"}).status_code == 422


def test_audit_rows_show_public_ids(api: TestClient, priya: dict[str, str]) -> None:
    key = "DT.POLICY.RATE_CHANGE_NO_REASON"
    assert (
        api.patch(
            f"/api/v1/rules/{key}", headers=priya, json={"enabled": False, "reason": "Integration check"}
        ).status_code
        == 200
    )
    assert (
        api.patch(
            f"/api/v1/rules/{key}", headers=priya, json={"enabled": True, "reason": "Integration check done"}
        ).status_code
        == 200
    )
    rows = api.get("/api/v1/audit-log", headers=priya, params={"entity": "rule"}).json()["items"]
    assert rows and all(len(r["entity_id"]) != UUID_LEN for r in rows)
    assert rows[0]["entity_id"] == key and rows[0]["action"] == "Rule resumed"

    activity = api.get("/api/v1/deals/DT-10482/activity", headers=priya)
    assert activity.status_code == 200
    for a in activity.json():
        assert a["hash"] and a["actor_name"] and len(a["entity_id"]) != UUID_LEN


def test_search_links_to_pages(api: TestClient, priya: dict[str, str]) -> None:
    hits = api.get("/api/v1/search", headers=priya, params={"q": "PAYMENT_MASKING"}).json()
    assert {"kind": "rule", "href": "/rules/DT.POLICY.PAYMENT_MASKING/blast-radius"}.items() <= next(
        h for h in hits if h["kind"] == "rule"
    ).items()
    deals = api.get("/api/v1/search", headers=priya, params={"q": "DT-10482"}).json()
    assert any(h["href"] == "/deals/DT-10482" for h in deals)


def test_rule_version_shows_the_cited_law(api: TestClient, priya: dict[str, str]) -> None:
    versions = api.get("/api/v1/rules/CA.CARS.EV_OIL_CHANGE/versions", headers=priya).json()
    v = api.get(f"/api/v1/rule-versions/{versions[-1]['id']}", headers=priya).json()
    assert v["citations"] and "conflicts" in v
    for c in v["citations"]:
        assert c["document"] and c["section_ref"] and c["section_text"]
        if c["highlight_start"] is not None:
            assert 0 <= c["highlight_start"] <= c["highlight_end"] <= len(c["section_text"])
    assert any(c["verification"] == "verified" and c["highlight_start"] is not None for c in v["citations"])
