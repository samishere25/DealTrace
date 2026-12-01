"""Event store tables (spec 5.2). deal_events is the only source of truth; deal_versions and
deal_current are derived and can be rebuilt from it."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, ForeignKey, Identity, Integer, Numeric, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import TZ, UUIDPK, Base, CreatedAt, Hash64, Json, Money, Rate

EVENT_TYPES: tuple[str, ...] = (
    "DEAL_CREATED", "CUSTOMER_ATTACHED", "VEHICLE_SELECTED", "TRADE_IN_ADDED", "PRICE_QUOTED",
    "PRICE_ACCEPTED", "TERMS_ACCEPTED", "FINANCE_TERMS_PROPOSED", "CREDIT_APP_SUBMITTED",
    "LENDER_DECISION", "RATE_CHANGED", "TERM_CHANGED", "DOWN_PAYMENT_CHANGED", "FEE_ADDED",
    "FEE_CHANGED", "PRODUCT_MENU_PRESENTED", "PRODUCT_ADDED", "PRODUCT_PRICE_CHANGED",
    "PRODUCT_REMOVED", "PRODUCT_DECLINED", "DISCLOSURE_PRESENTED", "DOCUMENT_ATTACHED",
    "NOTE_ADDED", "CONTRACT_SIGNED", "CANCELLATION_REQUESTED", "DEAL_UNWOUND",
)  # fmt: skip
DEAL_STATUSES = ("open", "price_accepted", "in_finance", "contracted", "cancelled", "unwound")
GENESIS_HASH = "0" * 64


class Deal(Base):
    """Stream identity only, never deal state. Tenant table (RLS)."""

    __tablename__ = "deals"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    dealer_id: Mapped[UUID] = mapped_column(ForeignKey("dealers.id", ondelete="RESTRICT"))
    deal_number: Mapped[str] = mapped_column(Text)
    external_ref: Mapped[str | None] = mapped_column(Text)
    customer_initials: Mapped[str | None] = mapped_column(Text)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[CreatedAt]


class DealEvent(Base):
    """Append-only: the app role has INSERT and SELECT only, and triggers block UPDATE, DELETE, TRUNCATE."""

    __tablename__ = "deal_events"

    id: Mapped[UUIDPK]
    global_position: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"))
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    seq: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(Text)
    schema_version: Mapped[int] = mapped_column(SmallInteger, server_default=text("1"))
    payload: Mapped[Json]
    actor_type: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(Text)
    correlation_id: Mapped[UUID | None]
    causation_id: Mapped[UUID | None]
    occurred_at: Mapped[TZ]
    recorded_at: Mapped[TZ]
    prev_hash: Mapped[Hash64]
    hash: Mapped[Hash64] = mapped_column(unique=True)


class DealVersion(Base):
    """[derived] Full deal state after each event; version_no counts material versions (spec 13)."""

    __tablename__ = "deal_versions"

    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    event_id: Mapped[UUID] = mapped_column(ForeignKey("deal_events.id", ondelete="RESTRICT"), unique=True)
    version_no: Mapped[int] = mapped_column(Integer)
    state: Mapped[Json]
    computed: Mapped[Json]
    state_hash: Mapped[Hash64]


class DealCurrent(Base):
    """[derived] One row per deal with its latest state."""

    __tablename__ = "deal_current"

    deal_id: Mapped[UUID] = mapped_column(ForeignKey("deals.id", ondelete="RESTRICT"), primary_key=True)
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    dealer_id: Mapped[UUID] = mapped_column(ForeignKey("dealers.id", ondelete="RESTRICT"))
    deal_number: Mapped[str] = mapped_column(Text)
    customer_initials: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    vehicle: Mapped[Json | None]
    vehicle_price: Mapped[Money | None]
    total_price: Mapped[Money | None]
    down_payment: Mapped[Money | None]
    amount_financed: Mapped[Money | None]
    monthly_payment: Mapped[Money | None]
    total_of_payments: Mapped[Money | None]
    apr: Mapped[Rate | None]
    term_months: Mapped[int | None] = mapped_column(SmallInteger)
    products: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'"))
    price_accepted_at: Mapped[TZ | None]
    contracted_at: Mapped[TZ | None]
    last_seq: Mapped[int] = mapped_column(Integer)
    head_hash: Mapped[Hash64]
    priority_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    open_findings: Mapped[int] = mapped_column(Integer, server_default=text("0"))


class EventHashCheckpoint(Base):
    """sha256-merkle-v1 checkpoint over all deal head hashes of one dealer group."""

    __tablename__ = "event_hash_checkpoints"

    id: Mapped[UUIDPK]
    dealer_group_id: Mapped[UUID] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    up_to_global_position: Mapped[int] = mapped_column(BigInteger)
    deal_count: Mapped[int] = mapped_column(Integer)
    merkle_root: Mapped[Hash64]
    prev_checkpoint_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("event_hash_checkpoints.id", ondelete="RESTRICT")
    )
    root_hash: Mapped[Hash64]
    algorithm: Mapped[str] = mapped_column(Text, server_default=text("'sha256-merkle-v1'"))
    created_at: Mapped[CreatedAt]


class Outbox(Base):
    """Transactional outbox; dead after 5 attempts. dealer_group_id is NULL for global topics."""

    __tablename__ = "outbox"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    topic: Mapped[str] = mapped_column(Text)
    payload: Mapped[Json]
    dealer_group_id: Mapped[UUID | None] = mapped_column(ForeignKey("dealer_groups.id", ondelete="RESTRICT"))
    available_at: Mapped[CreatedAt]
    processed_at: Mapped[TZ | None]
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text)


__all__ = [
    "DEAL_STATUSES", "EVENT_TYPES", "GENESIS_HASH", "Deal", "DealCurrent", "DealEvent", "DealVersion",
    "EventHashCheckpoint", "Outbox", "datetime",
]  # fmt: skip
