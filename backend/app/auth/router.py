"""POST /auth/login, /auth/refresh, /auth/logout and GET /me (spec 13.1, 13.2).

The access token goes in the response body (the frontend keeps it in memory); the refresh token goes in an
httpOnly, SameSite=Strict cookie scoped to /api/v1/auth.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Depends, Request, Response, status
from redis.asyncio import Redis

from app.auth import repository as repo
from app.auth import service
from app.auth.deps import CurrentUserDep, client_ip, request_id
from app.auth.ratelimit import LoginGuard
from app.auth.schemas import DemoAccountOut, DemoLoginIn, LoginIn, TokenOut, UserOut
from app.core.cache import get_redis
from app.core.config import Settings, get_settings
from app.core.db import tenant_session
from app.core.errors import ErrorCode, ErrorResponse, NotFound, error_response

REFRESH_COOKIE = "dt_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"

router = APIRouter(tags=["auth"])
ERRORS: dict[int | str, dict[str, Any]] = {401: {"model": ErrorResponse}, 429: {"model": ErrorResponse}}


def _set_refresh_cookie(response: Response, settings: Settings, raw: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE,
        raw,
        max_age=settings.jwt_refresh_ttl_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=settings.app_env not in ("local", "test"),
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, httponly=True, samesite="strict",
        secure=settings.app_env not in ("local", "test"),
    )  # fmt: skip


@router.post("/auth/login", response_model=TokenOut, responses=ERRORS)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> TokenOut:
    async with tenant_session(None) as session:
        issued = await service.login(
            session, LoginGuard(redis, settings), settings, email=body.email, password=body.password,
            ip=client_ip(request), request_id=request_id(request),
        )  # fmt: skip
    _set_refresh_cookie(response, settings, issued.refresh_token)
    return issued.token


@router.get("/auth/demo-accounts", response_model=list[DemoAccountOut])
async def demo_accounts(settings: Annotated[Settings, Depends(get_settings)]) -> list[DemoAccountOut]:
    """The seeded demo users for one-click sign-in on the login page. Empty when DEMO_QUICK_LOGIN is off."""
    async with tenant_session(None) as session:
        return await service.demo_accounts(session, settings)


@router.post("/auth/demo-login", response_model=TokenOut, responses={**ERRORS, 404: {"model": ErrorResponse}})
async def demo_login(
    body: DemoLoginIn,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> TokenOut:
    """One-click sign-in as a seeded demo user (no password). Works only while DEMO_QUICK_LOGIN is on."""
    async with tenant_session(None) as session:
        issued = await service.demo_login(
            session, LoginGuard(redis, settings), settings, email=body.email,
            ip=client_ip(request), request_id=request_id(request),
        )  # fmt: skip
    _set_refresh_cookie(response, settings, issued.refresh_token)
    return issued.token


@router.post("/auth/refresh", response_model=TokenOut, responses=ERRORS)
async def refresh(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
    dt_refresh: Annotated[str | None, Cookie()] = None,
) -> TokenOut | Response:
    async with tenant_session(None) as session:
        issued = await service.refresh(session, settings, dt_refresh)
    # The transaction above has committed, including any reuse revocation, before we refuse.
    if issued is None:
        refused = error_response(ErrorCode.UNAUTHORIZED, service.SESSION_ENDED)
        _clear_refresh_cookie(refused, settings)
        return refused
    _set_refresh_cookie(response, settings, issued.refresh_token)
    return issued.token


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    settings: Annotated[Settings, Depends(get_settings)],
    dt_refresh: Annotated[str | None, Cookie()] = None,
) -> Response:
    async with tenant_session(None) as session:
        await service.logout(session, dt_refresh)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_refresh_cookie(response, settings)
    return response


@router.get("/me", response_model=UserOut, responses={401: {"model": ErrorResponse}})
async def me(user: CurrentUserDep) -> UserOut:
    async with tenant_session(None) as session:
        row = await repo.user_by_id(session, user.id)
    if row is None:
        raise NotFound("User not found.")
    return service.user_out(row, list(user.grants))
