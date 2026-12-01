"""Real containers (Testcontainers): the roles script and the health checks.

Postgres runs pgvector/pgvector:pg16 with backend/initdb mounted exactly like docker-compose.yml.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError
from testcontainers.community.minio import MinioContainer
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from app.core.config import Settings
from app.core.db import dispose_engines
from app.core.health import CHECKS

pytestmark = pytest.mark.integration

INITDB = Path(__file__).resolve().parents[2] / "initdb"
ROLE_PASSWORDS = {
    "owner": "owner-pw-1",
    "app": "app-pw-1",
    "assistant": "assistant-pw-1",
    "sim": "sim-pw-1",
    "eval": "eval-pw-1",
}


@pytest.fixture(scope="module")
def postgres() -> Iterator[PostgresContainer]:
    pg = PostgresContainer(
        "pgvector/pgvector:pg16", username="postgres", password="super-pw", dbname="dealtrace"
    )
    pg.with_volume_mapping(str(INITDB), "/docker-entrypoint-initdb.d", "ro")
    for role, pw in ROLE_PASSWORDS.items():
        pg.with_env(f"DEALTRACE_{role.upper()}_PASSWORD", pw)
    with pg:
        yield pg


def _url(pg: PostgresContainer, role: str) -> str:
    host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
    return f"postgresql+psycopg://dealtrace_{role}:{ROLE_PASSWORDS[role]}@{host}:{port}/dealtrace"


def test_five_roles_can_log_in(postgres: PostgresContainer) -> None:
    for role in ROLE_PASSWORDS:
        engine = create_engine(_url(postgres, role))
        with engine.connect() as conn:
            assert conn.execute(text("SELECT current_user")).scalar() == f"dealtrace_{role}"
        engine.dispose()


def test_only_owner_can_create_objects(postgres: PostgresContainer) -> None:
    owner = create_engine(_url(postgres, "owner"))
    with owner.begin() as conn:
        conn.execute(text("CREATE TABLE phase0_probe (id int)"))
        conn.execute(text("DROP TABLE phase0_probe"))
        extensions = set(conn.execute(text("SELECT extname FROM pg_extension")).scalars())
    owner.dispose()
    assert {"vector", "btree_gist", "citext"} <= extensions

    app = create_engine(_url(postgres, "app"))
    with app.connect() as conn, pytest.raises(ProgrammingError):
        conn.execute(text("CREATE TABLE should_fail (id int)"))
    app.dispose()


def test_tenant_setting_is_transaction_local(postgres: PostgresContainer) -> None:
    app = create_engine(_url(postgres, "app"))
    with app.connect() as conn:
        with conn.begin():
            conn.execute(
                text("SELECT set_config('app.dealer_group_id', :g, true)"),
                {"g": "0193a000-0000-7000-8000-000000000001"},
            )
            assert conn.execute(text("SELECT current_setting('app.dealer_group_id')")).scalar() == (
                "0193a000-0000-7000-8000-000000000001"
            )
        with conn.begin():
            assert conn.execute(text("SELECT current_setting('app.dealer_group_id', true)")).scalar() in (
                None,
                "",
            )
    app.dispose()


async def test_health_checks_pass_against_real_services(
    postgres: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> None:
    with (
        RedisContainer("redis:7-alpine") as redis,
        MinioContainer("cgr.dev/chainguard/minio:latest") as minio,
    ):
        cfg = minio.get_config()
        client = minio.get_client()
        for bucket in ("dealtrace-docs", "dealtrace-models"):
            client.make_bucket(bucket)
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]
            database_url=_url(postgres, "app"),
            redis_url=f"redis://{redis.get_container_host_ip()}:{redis.get_exposed_port(6379)}/0",
            s3_endpoint_url=f"http://{cfg['endpoint']}",
            s3_access_key=cfg["access_key"],
            s3_secret_key=cfg["secret_key"],
        )
        import app.core.db as db

        monkeypatch.setattr(db, "get_settings", lambda: settings)
        await dispose_engines()
        try:
            assert set(CHECKS) == {"database", "redis", "minio"}
            for check in CHECKS.values():
                await check(settings)  # raises if the service is not reachable
        finally:
            await dispose_engines()
