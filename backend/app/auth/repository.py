"""Database access for users, roles, refresh tokens and API clients. users, user_roles and refresh_tokens
have no RLS (login must find the user first); services always filter by tenant."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import RefreshToken, User, UserRole


async def user_by_email(session: AsyncSession, email: str) -> User | None:
    return (await session.execute(select(User).where(User.email == email.strip()))).scalar_one_or_none()


async def user_by_id(session: AsyncSession, user_id: UUID) -> User | None:
    return await session.get(User, user_id)


async def grants_for(session: AsyncSession, user_id: UUID) -> list[tuple[str, UUID | None]]:
    rows = await session.execute(select(UserRole.role, UserRole.dealer_id).where(UserRole.user_id == user_id))
    return [(r.role, r.dealer_id) for r in rows]


async def touch_last_login(session: AsyncSession, user_id: UUID, at: datetime) -> None:
    await session.execute(update(User).where(User.id == user_id).values(last_login_at=at))


async def set_password_hash(session: AsyncSession, user_id: UUID, password_hash: str) -> None:
    await session.execute(update(User).where(User.id == user_id).values(password_hash=password_hash))


async def add_refresh_token(session: AsyncSession, token: RefreshToken) -> None:
    session.add(token)
    await session.flush()


async def refresh_token_by_hash(session: AsyncSession, token_hash: str) -> RefreshToken | None:
    stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def revoke_refresh_token(
    session: AsyncSession, token_id: UUID, at: datetime, replaced_by: UUID | None = None
) -> None:
    await session.execute(
        update(RefreshToken).where(RefreshToken.id == token_id).values(revoked_at=at, replaced_by=replaced_by)
    )


async def revoke_all_refresh_tokens(session: AsyncSession, user_id: UUID, at: datetime) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=at)
    )


@dataclass(frozen=True)
class ApiClientRow:
    id: UUID
    dealer_group_id: UUID
    name: str
    scopes: list[str]
    revoked_at: datetime | None


async def api_client_by_key_hash(session: AsyncSession, key_hash: str) -> ApiClientRow | None:
    """Through dealtrace_api_client_by_key (SECURITY DEFINER), because api_clients is under RLS."""
    row = (
        await session.execute(text("SELECT * FROM dealtrace_api_client_by_key(:h)"), {"h": key_hash})
    ).one_or_none()
    if row is None:
        return None
    return ApiClientRow(row.id, row.dealer_group_id, row.name, list(row.scopes or []), row.revoked_at)
