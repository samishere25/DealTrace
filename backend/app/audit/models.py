"""Audit log (append-only, its own hash chain) and job runs (spec 7.3)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ForeignKey, Text
from sqlalchemy.dialects.postgresql import INET
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, Hash64, Json


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID | None] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    at: Mapped[TZ]
    actor_type: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(Text)
    entity_id: Mapped[UUID | None]
    before: Mapped[Json | None]
    after: Mapped[Json | None]
    request_id: Mapped[UUID | None]
    ip: Mapped[str | None] = mapped_column(INET)
    prev_hash: Mapped[Hash64]
    hash: Mapped[Hash64] = mapped_column(unique=True)


class JobRun(Base):
    __tablename__ = "job_runs"

    id: Mapped[UUIDPK]
    job_name: Mapped[str] = mapped_column(Text)
    celery_task_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    stats: Mapped[Json | None]
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[TZ]
    finished_at: Mapped[TZ | None]


__all__ = ["AuditLog", "JobRun"]
