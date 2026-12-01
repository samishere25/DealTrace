"""Users, roles, refresh tokens and API clients (spec 5.1)."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import ARRAY, Boolean, ForeignKey, Text, text
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, CreatedAt, Hash64

Role = Literal["admin", "compliance_officer", "legal_reviewer", "auditor", "fi_manager"]
ROLES: tuple[Role, ...] = ("admin", "compliance_officer", "legal_reviewer", "auditor", "fi_manager")


class User(Base):
    """No RLS: login must find the user first; services filter by tenant."""

    __tablename__ = "users"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID | None] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_login_at: Mapped[TZ | None]
    created_at: Mapped[CreatedAt]


class UserRole(Base):
    __tablename__ = "user_roles"

    id: Mapped[UUIDPK]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    role: Mapped[str] = mapped_column(Text)
    dealer_id: Mapped[UUID | None] = mapped_column(ForeignKey("dealers.id", ondelete="RESTRICT"))
    granted_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    granted_at: Mapped[CreatedAt]


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[UUIDPK]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    token_hash: Mapped[Hash64] = mapped_column(unique=True)
    expires_at: Mapped[TZ]
    revoked_at: Mapped[TZ | None]
    replaced_by: Mapped[UUID | None] = mapped_column(ForeignKey("refresh_tokens.id", ondelete="RESTRICT"))


class ApiClient(Base):
    """DMS integrations such as the simulator. Tenant table (RLS)."""

    __tablename__ = "api_clients"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(Text)
    key_hash: Mapped[Hash64] = mapped_column(unique=True)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    revoked_at: Mapped[TZ | None]


__all__ = ["ROLES", "ApiClient", "RefreshToken", "Role", "User", "UserRole"]
