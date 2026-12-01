"""FastAPI dependencies: the signed-in user, role and action checks, dealer scoping, tenant sessions
and API-client authentication (spec 13.2, 13.3)."""

from __future__ import annotations

import ipaddress
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import repository as repo
from app.auth.permissions import ALL_DEALERS, OWN_DEALER, Action
from app.core.config import Settings, get_settings
from app.core.db import tenant_session
from app.core.errors import Forbidden, Unauthorized
from app.core.security import InvalidToken, decode_access_token, sha256_token

bearer = HTTPBearer(auto_error=False, description="Access token from POST /api/v1/auth/login")
NOT_SIGNED_IN = "Sign in to continue."


@dataclass(frozen=True)
class CurrentUser:
    id: UUID
    dealer_group_id: UUID | None
    email: str
    display_name: str
    grants: tuple[tuple[str, UUID | None], ...]

    @property
    def roles(self) -> set[str]:
        return {role for role, _ in self.grants}

    @property
    def group_roles(self) -> set[str]:
        """Roles granted for the whole dealer group."""
        return {role for role, dealer in self.grants if dealer is None}

    def dealer_scope(self, action: Action = Action.READ) -> frozenset[UUID] | None:
        """None: every dealer in the group. Otherwise the dealers where this action is allowed."""
        if self.group_roles & ALL_DEALERS.get(action, frozenset()):
            return None
        allowed = ALL_DEALERS.get(action, frozenset()) | OWN_DEALER.get(action, frozenset())
        return frozenset(d for role, d in self.grants if d is not None and role in allowed)

    def can(self, action: Action, dealer_id: UUID | None = None) -> bool:
        scope = self.dealer_scope(action)
        if scope is None:
            return True
        return bool(scope) if dealer_id is None else dealer_id in scope


def client_ip(request: Request) -> str | None:
    """The socket peer address, only when it is a real IP (audit_log.ip is INET)."""
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def request_id(request: Request) -> UUID | None:
    try:
        return UUID(str(getattr(request.state, "request_id", "")))
    except ValueError:
        return None


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise Unauthorized(NOT_SIGNED_IN)
    try:
        claims = decode_access_token(credentials.credentials, secret=settings.jwt_secret.get_secret_value())
    except InvalidToken as exc:
        raise Unauthorized("Your session has expired. Sign in again.") from exc
    # Roles and status are read from the database on every request, so a revoked role or a deactivated
    # account takes effect at once instead of when the token expires.
    async with tenant_session(None) as session:
        user = await repo.user_by_id(session, claims.user_id)
        if user is None or not user.is_active:
            raise Unauthorized(NOT_SIGNED_IN)
        grants = tuple(await repo.grants_for(session, user.id))
    current = CurrentUser(user.id, user.dealer_group_id, str(user.email), user.display_name, grants)
    request.state.user = current
    request.state.dealer_group_id = current.dealer_group_id
    return current


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require(action: Action) -> Callable[[CurrentUser], Coroutine[Any, Any, CurrentUser]]:
    """Allow when the user may perform `action` for at least one dealer; routes filter by dealer_scope()."""

    async def check(user: CurrentUserDep) -> CurrentUser:
        if not user.can(action):
            raise Forbidden("Your role does not allow this action.")
        return user

    return check


def require_role(*roles: str) -> Callable[[CurrentUser], Coroutine[Any, Any, CurrentUser]]:
    async def check(user: CurrentUserDep) -> CurrentUser:
        if not user.roles & set(roles):
            raise Forbidden("Your role does not allow this action.")
        return user

    return check


async def tenant_db(user: CurrentUserDep) -> AsyncIterator[AsyncSession]:
    """A transaction with app.dealer_group_id set to the caller's group (RLS)."""
    async with tenant_session(user.dealer_group_id) as session:
        yield session


TenantDb = Annotated[AsyncSession, Depends(tenant_db)]


@dataclass(frozen=True)
class ApiClientPrincipal:
    id: UUID
    dealer_group_id: UUID
    name: str
    scopes: frozenset[str]


def require_api_client(scope: str) -> Callable[..., Coroutine[Any, Any, ApiClientPrincipal]]:
    """X-API-Key authentication for DMS integrations such as the simulator."""

    async def check(
        request: Request, x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None
    ) -> ApiClientPrincipal:
        if not x_api_key:
            raise Unauthorized("Send the API key in the X-API-Key header.")
        async with tenant_session(None) as session:
            row = await repo.api_client_by_key_hash(session, sha256_token(x_api_key))
        if row is None or row.revoked_at is not None:
            raise Unauthorized("The API key is not valid.")
        if scope not in row.scopes:
            raise Forbidden(f"The API key lacks the {scope} scope.")
        principal = ApiClientPrincipal(row.id, row.dealer_group_id, row.name, frozenset(row.scopes))
        request.state.dealer_group_id = principal.dealer_group_id
        request.state.api_client = principal
        return principal

    return check
