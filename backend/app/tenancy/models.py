"""Dealer groups and rooftops (spec 5.1)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import CHAR, ForeignKey, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import UUIDPK, Base, CreatedAt


class DealerGroup(Base):
    __tablename__ = "dealer_groups"

    id: Mapped[UUIDPK]
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[CreatedAt]


class Dealer(Base):
    """Tenant table (RLS)."""

    __tablename__ = "dealers"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    state_code: Mapped[str] = mapped_column(CHAR(2))
    license_no: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text, server_default=text("'America/Los_Angeles'"))


__all__ = ["Dealer", "DealerGroup"]
