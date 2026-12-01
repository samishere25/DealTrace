"""Assistant threads and messages (spec 7.3). Threads are tenant rows; messages follow their thread."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import UUIDPK, Base, CreatedAt, Json


class AssistantThread(Base):
    __tablename__ = "assistant_threads"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    deal_id: Mapped[UUID | None] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"))
    finding_id: Mapped[UUID | None] = mapped_column(ForeignKey("findings.id", ondelete="RESTRICT"))
    title: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[CreatedAt]


class AssistantMessage(Base):
    __tablename__ = "assistant_messages"

    id: Mapped[UUIDPK]
    thread_id: Mapped[UUID] = mapped_column(ForeignKey("assistant_threads.id", ondelete="RESTRICT"))
    role: Mapped[str] = mapped_column(Text)
    content: Mapped[str | None] = mapped_column(Text)
    tool_name: Mapped[str | None] = mapped_column(Text)
    tool_args: Mapped[Json | None]
    tool_result_summary: Mapped[Json | None]
    model: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[CreatedAt]


__all__ = ["AssistantMessage", "AssistantThread"]
