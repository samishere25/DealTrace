"""Database engines and sessions (spec section 4).

One engine per database role. The API uses async sessions, Celery uses sync sessions; both use psycopg 3.
Every tenant-scoped transaction sets app.dealer_group_id with set_config(..., is_local => true), which is
the parameterised form of SET LOCAL, so row-level security policies see the caller's dealer group.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from uuid import UUID

from fastapi import Request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import DbRole, get_settings
from app.core.otel import instrument_sqlalchemy

SET_TENANT_SQL = text("SELECT set_config('app.dealer_group_id', :gid, true)")

_async_engines: dict[DbRole, AsyncEngine] = {}
_sync_engines: dict[DbRole, Engine] = {}


class Base(DeclarativeBase):
    """Declarative base for every model (tables arrive in phase 1)."""


def async_engine(role: DbRole = "app") -> AsyncEngine:
    if role not in _async_engines:
        engine = create_async_engine(get_settings().database_url_for(role), pool_pre_ping=True)
        instrument_sqlalchemy(engine.sync_engine)
        _async_engines[role] = engine
    return _async_engines[role]


def sync_engine(role: DbRole = "app") -> Engine:
    if role not in _sync_engines:
        engine = create_engine(get_settings().database_url_for(role), pool_pre_ping=True)
        instrument_sqlalchemy(engine)
        _sync_engines[role] = engine
    return _sync_engines[role]


@asynccontextmanager
async def tenant_session(dealer_group_id: UUID | None, role: DbRole = "app") -> AsyncIterator[AsyncSession]:
    """One transaction; commits on success, rolls back on error."""
    factory = async_sessionmaker(async_engine(role), expire_on_commit=False)
    async with factory() as session, session.begin():
        if dealer_group_id is not None:
            await session.execute(SET_TENANT_SQL, {"gid": str(dealer_group_id)})
        yield session


@contextmanager
def sync_tenant_session(dealer_group_id: UUID | None, role: DbRole = "app") -> Iterator[Session]:
    """Sync variant for Celery tasks; workers pass the dealer group per task."""
    factory = sessionmaker(sync_engine(role), expire_on_commit=False)
    with factory() as session, session.begin():
        if dealer_group_id is not None:
            session.execute(SET_TENANT_SQL, {"gid": str(dealer_group_id)})
        yield session


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency. Auth (phase 2) puts the caller's dealer group on request.state."""
    dealer_group_id: UUID | None = getattr(request.state, "dealer_group_id", None)
    async with tenant_session(dealer_group_id) as session:
        yield session


async def dispose_engines() -> None:
    """Close every engine that was created; used on shutdown and between tests."""
    for engine in _async_engines.values():
        await engine.dispose()
    for sync in _sync_engines.values():
        sync.dispose()
    _async_engines.clear()
    _sync_engines.clear()
