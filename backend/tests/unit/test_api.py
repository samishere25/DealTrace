"""API shell: health shape, error shape, request ids. Dependencies are replaced with fakes here;
tests/integration/test_health_live.py runs the same checks against real containers."""

from collections.abc import Iterator

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import InvalidTransition, NotFound
from app.core.health import CheckFn, get_checks
from app.main import create_app


async def _ok(_: Settings) -> None:
    return None


async def _down(_: Settings) -> None:
    raise ConnectionRefusedError("postgres://user:pw@host refused")


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    probe = APIRouter(prefix="/api/v1/_probe")

    @probe.get("/missing")
    async def missing() -> None:
        raise NotFound("Deal DT-00000 was not found.")

    @probe.post("/transition")
    async def transition() -> None:
        raise InvalidTransition("Cannot activate: cited document is withdrawn")

    @probe.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail")

    @probe.get("/typed")
    async def typed(n: int) -> dict[str, int]:
        return {"n": n}

    app.include_router(probe)
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _use_checks(client: TestClient, checks: dict[str, CheckFn]) -> None:
    client.app.dependency_overrides[get_checks] = lambda: checks  # type: ignore[attr-defined]


def test_health_ok(client: TestClient) -> None:
    _use_checks(client, {"database": _ok, "redis": _ok, "minio": _ok})
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert set(body) == {"status", "version", "uptime_s", "checks"}
    assert {k: v["status"] for k, v in body["checks"].items()} == {
        "database": "ok",
        "redis": "ok",
        "minio": "ok",
    }


def test_health_degraded_hides_error_details(client: TestClient) -> None:
    _use_checks(client, {"database": _down, "redis": _ok, "minio": _ok})
    r = client.get("/api/v1/health")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"] == {
        "status": "error",
        "latency_ms": body["checks"]["database"]["latency_ms"],
        "error": "ConnectionRefusedError",
    }
    assert "pw" not in r.text


def test_error_shape_for_app_errors(client: TestClient) -> None:
    r = client.get("/api/v1/_probe/missing")
    assert r.status_code == 404
    assert r.json() == {"error": {"code": "not_found", "message": "Deal DT-00000 was not found."}}
    r = client.post("/api/v1/_probe/transition")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "invalid_transition"


def test_error_shape_for_validation_unknown_routes_and_crashes(client: TestClient) -> None:
    r = client.get("/api/v1/_probe/typed", params={"n": "x"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    r = client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    r = client.get("/api/v1/_probe/boom")
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "internal_error", "message": "Something went wrong. Try again."}}


def test_request_id_is_echoed_or_created(client: TestClient) -> None:
    _use_checks(client, {"database": _ok})
    r = client.get("/api/v1/health", headers={"X-Request-ID": "req-123"})
    assert r.headers["x-request-id"] == "req-123"
    r = client.get("/api/v1/health", headers={"X-Request-ID": "bad id\nwith newline"})
    assert r.headers["x-request-id"] != "bad id\nwith newline"
    assert len(r.headers["x-request-id"]) == 36


def test_cors_allows_the_frontend_dev_server(client: TestClient) -> None:
    r = client.options(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_openapi_is_published(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    assert spec["info"]["title"] == "DealTrace API"
    assert "/api/v1/health" in spec["paths"]
