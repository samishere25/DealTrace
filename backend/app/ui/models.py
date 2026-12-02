"""Saved what-if scenarios (migration 0016). Tenant table (RLS)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import UUIDPK, Base, CreatedAt, Json


class WhatifBranch(Base):
    __tablename__ = "whatif_branches"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="CASCADE"), index=False)
    name: Mapped[str] = mapped_column(Text)
    base_version: Mapped[int] = mapped_column(Integer)
    params: Mapped[Json]
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[CreatedAt]
