"""Password hashing (Argon2id), access tokens (JWT HS256) and secret-token hashing (spec 5.1, 13.2)."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core import clock

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"  # noqa: S105  (JWT `typ` claim value, not a secret)

_hasher = PasswordHasher()  # argon2-cffi defaults to Argon2id
# Verified against when the email is unknown, so timing does not reveal which accounts exist.
_DUMMY_HASH = _hasher.hash("dealtrace-timing-equaliser")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def sha256_token(raw: str) -> str:
    """Refresh tokens and API keys are stored only as this hash (CHAR(64))."""
    return hashlib.sha256(raw.encode()).hexdigest()


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def new_api_key() -> str:
    return "dt_" + secrets.token_urlsafe(32)


@dataclass(frozen=True)
class AccessClaims:
    user_id: UUID
    dealer_group_id: UUID | None
    roles: tuple[str, ...]
    expires_at: datetime


def create_access_token(
    *, user_id: UUID, dealer_group_id: UUID | None, roles: list[str], secret: str, ttl: timedelta
) -> tuple[str, datetime]:
    issued = clock.now()
    expires = issued + ttl
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "dealer_group_id": str(dealer_group_id) if dealer_group_id else None,
        "roles": sorted(set(roles)),
        "typ": ACCESS_TOKEN_TYPE,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid4().hex,
    }
    return jwt.encode(payload, secret, algorithm=JWT_ALGORITHM), expires


class InvalidToken(Exception):
    pass


def decode_access_token(token: str, *, secret: str) -> AccessClaims:
    try:
        data = jwt.decode(
            token,
            secret,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat", "typ"]},
            leeway=5,
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(type(exc).__name__) from exc
    if data.get("typ") != ACCESS_TOKEN_TYPE:
        raise InvalidToken("wrong token type")
    try:
        group = data.get("dealer_group_id")
        return AccessClaims(
            user_id=UUID(data["sub"]),
            dealer_group_id=UUID(group) if group else None,
            roles=tuple(data.get("roles") or ()),
            expires_at=datetime.fromtimestamp(data["exp"], tz=clock.now().tzinfo),
        )
    except (ValueError, TypeError) as exc:
        raise InvalidToken("malformed claims") from exc
