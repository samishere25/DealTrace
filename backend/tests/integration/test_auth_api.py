"""Phase 2 through the real API: login, /me, refresh rotation, lockout, tenant isolation, roles, API keys,
and the audit chain. Needs Docker (Postgres + Redis containers)."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import Engine, text
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from app.core.cache import get_redis
from app.core.config import get_settings
from app.core.db import new_id
from app.core.security import hash_password, new_api_key, sha256_token
from tests.integration.conftest import role_url

pytestmark = pytest.mark.integration

PASSWORD = "correct-horse-battery"
Engines = Callable[[str], Engine]


@pytest.fixture(scope="module")
def redis_url() -> Iterator[str]:
    with RedisContainer("redis:7-alpine") as r:
        yield f"redis://{r.get_container_host_ip()}:{r.get_exposed_port(6379)}/0"


@pytest.fixture(scope="module")
def people(engines: Engines) -> dict[str, Any]:
    """Two groups; A has a compliance officer, an auditor and an F&I manager for one rooftop."""
    ids: dict[str, Any] = {k: new_id() for k in (
        "ga", "gb", "sj", "fresno", "other", "priya", "marcus", "jordan", "bob", "client",
    )}  # fmt: skip
    ids["api_key"] = new_api_key()
    pw = hash_password(PASSWORD)
    with engines("owner").begin() as c:
        c.execute(
            text(
                "INSERT INTO dealer_groups (id, name) VALUES (:a, 'Harborline Auto Group (auth)'), (:b, 'Other Group (auth)')"
            ),
            {"a": ids["ga"], "b": ids["gb"]},
        )
        c.execute(
            text("""INSERT INTO dealers (id, dealer_group_id, name, city, state_code) VALUES
                          (:sj, :ga, 'Harborline Motors San Jose (auth)', 'San Jose', 'CA'),
                          (:fr, :ga, 'Harborline Motors Fresno (auth)', 'Fresno', 'CA'),
                          (:ot, :gb, 'Other Motors (auth)', 'Reno', 'CA')"""),
            {"sj": ids["sj"], "fr": ids["fresno"], "ot": ids["other"], "ga": ids["ga"], "gb": ids["gb"]},
        )
        for key, group, email, name in (
            ("priya", "ga", "priya.auth@example.test", "Priya Shah"),
            ("marcus", "ga", "marcus.auth@example.test", "Marcus Reed"),
            ("jordan", "ga", "jordan.auth@example.test", "Jordan Lee"),
            ("bob", "gb", "bob.auth@example.test", "Bob Other"),
        ):
            c.execute(
                text("""INSERT INTO users (id, dealer_group_id, email, password_hash, display_name)
                              VALUES (:id, :g, :e, :pw, :n)"""),
                {"id": ids[key], "g": ids[group], "e": email, "pw": pw, "n": name},
            )
        for user, role, dealer in (
            ("priya", "compliance_officer", None),
            ("marcus", "auditor", None),
            ("jordan", "fi_manager", "sj"),
            ("bob", "compliance_officer", None),
        ):
            c.execute(
                text("INSERT INTO user_roles (id, user_id, role, dealer_id) VALUES (:id, :u, :r, :d)"),
                {"id": new_id(), "u": ids[user], "r": role, "d": ids[dealer] if dealer else None},
            )
        c.execute(
            text("""INSERT INTO api_clients (id, dealer_group_id, name, key_hash, scopes)
                          VALUES (:id, :g, 'DMS simulator', :h, '{events:write}')"""),
            {"id": ids["client"], "g": ids["ga"], "h": sha256_token(ids["api_key"])},
        )
    return ids


@pytest.fixture
def client(migrated: PostgresContainer, people: dict[str, Any], redis_url: str) -> Iterator[TestClient]:
    os.environ["DATABASE_URL"] = role_url(migrated, "app")
    os.environ["JWT_SECRET"] = "integration-test-secret-0123456789abcdef"
    os.environ["REDIS_URL"] = redis_url
    get_settings.cache_clear()
    from app.core import db
    from app.main import create_app

    app = create_app()
    redis = Redis.from_url(redis_url, decode_responses=True)
    app.dependency_overrides[get_redis] = lambda: redis
    with TestClient(app) as c:
        yield c
    db._async_engines.clear()
    get_settings.cache_clear()


def _flush_redis(url: str) -> None:
    import redis as sync_redis

    sync_redis.Redis.from_url(url).flushdb()


def _login(client: TestClient, email: str, password: str = PASSWORD) -> Any:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_me_and_refresh_cookie(client: TestClient, redis_url: str) -> None:
    _flush_redis(redis_url)
    r = _login(client, "priya.auth@example.test")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 900
    assert body["user"] == {
        **body["user"],
        "name": "Priya Shah",
        "role": "Compliance Officer",
        "initials": "PS",
    }
    cookie = r.headers["set-cookie"]
    assert (
        "dt_refresh=" in cookie
        and "HttpOnly" in cookie
        and "SameSite=strict" in cookie.replace("Strict", "strict")
    )
    me = client.get("/api/v1/me", headers=_auth(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["roles"] == ["compliance_officer"]


def test_wrong_password_and_lockout(client: TestClient, redis_url: str) -> None:
    _flush_redis(redis_url)
    for _ in range(10):
        _flush_redis_ip_keys(redis_url)
        r = _login(client, "marcus.auth@example.test", "wrong")
        assert r.status_code in (401, 429)
    _flush_redis_ip_keys(redis_url)
    r = _login(client, "marcus.auth@example.test")  # right password, but the account is locked
    assert r.status_code == 429
    assert "locked" in r.json()["error"]["message"]


def _flush_redis_ip_keys(url: str) -> None:
    import redis as sync_redis

    r = sync_redis.Redis.from_url(url)
    for key in r.scan_iter("login:ip:*"):
        r.delete(key)


def test_ip_rate_limit(client: TestClient, redis_url: str) -> None:
    _flush_redis(redis_url)
    codes = [_login(client, "nobody@example.test", "x").status_code for _ in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429


def test_refresh_rotates_and_reuse_revokes_the_family(client: TestClient, redis_url: str) -> None:
    _flush_redis(redis_url)
    first = _login(client, "priya.auth@example.test")
    old = first.cookies.get("dt_refresh")
    assert old
    rotated = client.post("/api/v1/auth/refresh", cookies={"dt_refresh": old})
    assert rotated.status_code == 200
    new = rotated.cookies.get("dt_refresh")
    assert new and new != old
    replay = client.post("/api/v1/auth/refresh", cookies={"dt_refresh": old})  # stolen token reused
    assert replay.status_code == 401
    after = client.post("/api/v1/auth/refresh", cookies={"dt_refresh": new})  # the whole family is revoked
    assert after.status_code == 401


def test_logout_revokes_refresh_token(client: TestClient, redis_url: str) -> None:
    _flush_redis(redis_url)
    raw = _login(client, "priya.auth@example.test").cookies.get("dt_refresh")
    assert client.post("/api/v1/auth/logout", cookies={"dt_refresh": raw}).status_code == 204
    assert client.post("/api/v1/auth/refresh", cookies={"dt_refresh": raw}).status_code == 401


def test_tenant_isolation_and_dealer_scope(client: TestClient, redis_url: str) -> None:
    _flush_redis(redis_url)
    priya = _login(client, "priya.auth@example.test").json()["access_token"]
    names = {d["name"] for d in client.get("/api/v1/dealers", headers=_auth(priya)).json()}
    assert names == {"Harborline Motors San Jose (auth)", "Harborline Motors Fresno (auth)"}
    one = client.get("/api/v1/dealers", headers=_auth(priya)).json()[0]
    assert (
        set(one) == {"id", "name", "city", "state", "group"}
        and one["group"] == "Harborline Auto Group (auth)"
    )

    _flush_redis_ip_keys(redis_url)
    bob = _login(client, "bob.auth@example.test").json()["access_token"]
    assert {d["name"] for d in client.get("/api/v1/dealers", headers=_auth(bob)).json()} == {
        "Other Motors (auth)"
    }

    _flush_redis_ip_keys(redis_url)
    jordan = _login(client, "jordan.auth@example.test").json()["access_token"]
    assert [d["name"] for d in client.get("/api/v1/dealers", headers=_auth(jordan)).json()] == [
        "Harborline Motors San Jose (auth)"
    ]


def test_login_is_audited_and_chain_verifies(client: TestClient, engines: Engines, redis_url: str) -> None:
    _flush_redis(redis_url)
    _login(client, "priya.auth@example.test")
    import asyncio

    from app.audit.service import verify
    from app.core.db import tenant_session

    async def check() -> Any:
        async with tenant_session(None) as s:
            return await verify(s)

    result = asyncio.run(check())
    assert result.valid and result.checked >= 1
    with engines("owner").connect() as c:
        assert c.execute(text("SELECT count(*) FROM audit_log WHERE action = 'USER_LOGIN'")).scalar() >= 1


def test_api_key_dependency(client: TestClient, people: dict[str, Any]) -> None:
    from fastapi import APIRouter, Depends

    from app.auth.deps import ApiClientPrincipal, require_api_client

    probe = APIRouter()

    @probe.get("/api/v1/_probe/ingest")
    async def ingest(p: ApiClientPrincipal = Depends(require_api_client("events:write"))) -> dict[str, str]:  # noqa: B008
        return {"group": str(p.dealer_group_id)}

    client.app.include_router(probe)  # type: ignore[attr-defined]
    ok = client.get("/api/v1/_probe/ingest", headers={"X-API-Key": people["api_key"]})
    assert ok.status_code == 200 and ok.json() == {"group": str(people["ga"])}
    assert client.get("/api/v1/_probe/ingest").status_code == 401
    assert client.get("/api/v1/_probe/ingest", headers={"X-API-Key": "dt_wrong"}).status_code == 401
