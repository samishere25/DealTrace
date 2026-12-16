"""Login, refresh-token rotation and logout (spec 13.2, 13.5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit
from app.auth import repository as repo
from app.auth.demo import DEMO_USERS, demo_user
from app.auth.models import RefreshToken, User
from app.auth.ratelimit import LoginGuard
from app.auth.schemas import DemoAccountOut, TokenOut, UserOut, initials_of, main_role
from app.core import clock
from app.core.config import Settings
from app.core.db import new_id
from app.core.errors import NotFound, Unauthorized
from app.core.security import (
    create_access_token,
    hash_password,
    new_refresh_token,
    password_needs_rehash,
    sha256_token,
    verify_password,
)

log = structlog.get_logger(__name__)
BAD_CREDENTIALS = "The email or password is not correct."
SESSION_ENDED = "Your session has ended. Sign in again."
QUICK_LOGIN_OFF = "One-click demo sign-in is turned off. Sign in with your email and password."


def user_out(user: User, grants: list[tuple[str, UUID | None]]) -> UserOut:
    roles = {role for role, _ in grants}
    return UserOut(
        id=str(user.id),
        name=user.display_name,
        role=main_role(roles),
        email=str(user.email),
        initials=initials_of(user.display_name),
        roles=sorted(roles),
    )


@dataclass(frozen=True)
class IssuedSession:
    token: TokenOut
    refresh_token: str


async def _issue(session: AsyncSession, settings: Settings, user: User) -> IssuedSession:
    grants = await repo.grants_for(session, user.id)
    access, expires = create_access_token(
        user_id=user.id,
        dealer_group_id=user.dealer_group_id,
        roles=[r for r, _ in grants],
        secret=settings.jwt_secret.get_secret_value(),
        ttl=timedelta(minutes=settings.jwt_access_ttl_min),
    )
    raw = new_refresh_token()
    await repo.add_refresh_token(
        session,
        RefreshToken(
            id=new_id(),
            user_id=user.id,
            token_hash=sha256_token(raw),
            expires_at=clock.now() + timedelta(days=settings.jwt_refresh_ttl_days),
        ),
    )
    token = TokenOut(
        access_token=access,
        expires_in=settings.jwt_access_ttl_min * 60,
        expires_at=expires,
        user=user_out(user, grants),
    )
    return IssuedSession(token, raw)


async def login(
    session: AsyncSession,
    guard: LoginGuard,
    settings: Settings,
    *,
    email: str,
    password: str,
    ip: str | None,
    request_id: UUID | None,
) -> IssuedSession:
    await guard.check_ip(ip or "unknown")
    await guard.check_not_locked(email)
    user = await repo.user_by_email(session, email)
    ok = verify_password(user.password_hash if user else None, password)
    if user is None or not ok or not user.is_active:
        locked = await guard.record_failure(email)
        log.info("login_failed", locked=locked)
        raise Unauthorized(BAD_CREDENTIALS)
    await guard.record_success(email)
    if password_needs_rehash(user.password_hash):
        await repo.set_password_hash(session, user.id, hash_password(password))
    now = clock.now()
    await repo.touch_last_login(session, user.id, now)
    issued = await _issue(session, settings, user)
    await audit.append(
        session,
        audit.AuditEntry(
            action="USER_LOGIN",
            actor_type="user",
            actor_id=str(user.id),
            dealer_group_id=user.dealer_group_id,
            entity_type="user",
            entity_id=user.id,
            request_id=request_id,
            ip=ip,
        ),
    )
    return issued


async def demo_accounts(session: AsyncSession, settings: Settings) -> list[DemoAccountOut]:
    """The demo users that exist and are active, for one-click sign-in. Empty when it is turned off."""
    if not settings.demo_quick_login:
        return []
    out: list[DemoAccountOut] = []
    for u in DEMO_USERS:
        user = await repo.user_by_email(session, u.email)
        if user is None or not user.is_active:
            continue
        out.append(DemoAccountOut(email=u.email, name=user.display_name, role=main_role({u.role}),
                                  rooftop=u.rooftop, initials=initials_of(user.display_name)))  # fmt: skip
    return out


async def demo_login(
    session: AsyncSession,
    guard: LoginGuard,
    settings: Settings,
    *,
    email: str,
    ip: str | None,
    request_id: UUID | None,
) -> IssuedSession:
    """One-click sign-in as a seeded demo user, without a password. Only the five demo addresses, only while
    DEMO_QUICK_LOGIN is on. Audited like a normal sign-in, with the method recorded."""
    if not settings.demo_quick_login:
        raise NotFound(QUICK_LOGIN_OFF)
    await guard.check_ip(ip or "unknown")
    known = demo_user(email)
    user = await repo.user_by_email(session, known.email) if known else None
    if user is None or not user.is_active:
        raise Unauthorized("That is not a demo account.")
    now = clock.now()
    await repo.touch_last_login(session, user.id, now)
    issued = await _issue(session, settings, user)
    await audit.append(
        session,
        audit.AuditEntry(
            action="USER_LOGIN",
            actor_type="user",
            actor_id=str(user.id),
            dealer_group_id=user.dealer_group_id,
            entity_type="user",
            entity_id=user.id,
            after={"method": "demo_one_click"},
            request_id=request_id,
            ip=ip,
        ),
    )
    return issued


async def refresh(session: AsyncSession, settings: Settings, raw_token: str | None) -> IssuedSession | None:
    """Rotate: the presented token is revoked and replaced. Presenting a revoked token again means it
    leaked, so every live token of that user is revoked.

    Returns None when the token is refused. It does not raise, so the caller's transaction still commits
    the reuse revocation; the router turns None into 401.
    """
    if not raw_token:
        return None
    now = clock.now()
    current = await repo.refresh_token_by_hash(session, sha256_token(raw_token))
    if current is None:
        return None
    if current.revoked_at is not None:
        await repo.revoke_all_refresh_tokens(session, current.user_id, now)
        log.warning("refresh_token_reuse", user_id=str(current.user_id))
        return None
    if current.expires_at <= now:
        return None
    user = await repo.user_by_id(session, current.user_id)
    if user is None or not user.is_active:
        return None
    issued = await _issue(session, settings, user)
    replacement = await repo.refresh_token_by_hash(session, sha256_token(issued.refresh_token))
    await repo.revoke_refresh_token(session, current.id, now, replacement.id if replacement else None)
    return issued


async def logout(session: AsyncSession, raw_token: str | None) -> None:
    if not raw_token:
        return
    current = await repo.refresh_token_by_hash(session, sha256_token(raw_token))
    if current is not None and current.revoked_at is None:
        await repo.revoke_refresh_token(session, current.id, clock.now())
