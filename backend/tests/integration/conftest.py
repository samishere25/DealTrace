"""Shared Testcontainers Postgres (pgvector, with backend/initdb roles) migrated to head."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import Engine, create_engine
from testcontainers.community.postgres import PostgresContainer

from alembic import command
from app.core.config import get_settings

BACKEND = Path(__file__).resolve().parents[2]
ROLE_PASSWORDS = {
    "owner": "owner-pw-1",
    "app": "app-pw-1",
    "assistant": "assistant-pw-1",
    "sim": "sim-pw-1",
    "eval": "eval-pw-1",
}


@pytest.fixture(scope="session")
def pg() -> Iterator[PostgresContainer]:
    container = PostgresContainer(
        "pgvector/pgvector:pg16", username="postgres", password="super-pw", dbname="dealtrace"
    )
    for role, pw in ROLE_PASSWORDS.items():
        container.with_env(f"DEALTRACE_{role.upper()}_PASSWORD", pw)
    with container:
        run_initdb(container)
        yield container


def run_initdb(container: PostgresContainer) -> None:
    """backend/initdb, as the image's entrypoint would run it, through exec rather than a bind mount: when the tests
    themselves run in a container (scripts/dev.ps1 test), the Docker daemon cannot see this container's paths."""
    for script in sorted((BACKEND / "initdb").glob("*.sh")):
        result = container.exec(["bash", "-c", script.read_text(encoding="utf-8")])
        assert result.exit_code == 0, result.output.decode(errors="replace")


def role_url(pg: PostgresContainer, role: str) -> str:
    host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
    if role == "superuser":
        return f"postgresql+psycopg://postgres:super-pw@{host}:{port}/dealtrace"
    return f"postgresql+psycopg://dealtrace_{role}:{ROLE_PASSWORDS[role]}@{host}:{port}/dealtrace"


def alembic_config(pg: PostgresContainer) -> Config:
    os.environ["DATABASE_URL_OWNER"] = role_url(pg, "owner")
    get_settings.cache_clear()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    return cfg


@pytest.fixture(scope="session")
def migrated(pg: PostgresContainer) -> PostgresContainer:
    command.upgrade(alembic_config(pg), "head")
    return pg


@pytest.fixture(scope="session")
def engines(migrated: PostgresContainer) -> Iterator[Callable[[str], Engine]]:
    made: dict[str, Engine] = {}

    def get(role: str) -> Engine:
        if role not in made:
            made[role] = create_engine(role_url(migrated, role))
        return made[role]

    yield get
    for engine in made.values():
        engine.dispose()
