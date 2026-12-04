"""Exported evidence packs (migration 0019). Tenant table (RLS), append-only for the app role."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, CreatedAt, Hash64, Json


class EvidencePack(Base):
    __tablename__ = "evidence_packs"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"))
    bucket: Mapped[str] = mapped_column(Text)
    object_key: Mapped[str] = mapped_column(Text)
    object_version_id: Mapped[str | None] = mapped_column(Text)
    zip_sha256: Mapped[Hash64]
    size_bytes: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[Json]
    head_hash: Mapped[Hash64]
    merkle_root: Mapped[Hash64 | None]
    retain_until: Mapped[TZ]
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[CreatedAt]

    @property
    def retained(self) -> bool:
        return self.retain_until > datetime.now(self.retain_until.tzinfo)


__all__ = ["EvidencePack"]
