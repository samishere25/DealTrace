"""Append path (spec 5.4), in one transaction:

1. pg_advisory_xact_lock on the deal stream, so there is one writer per deal.
2. Read the last seq and hash; return the existing event if (source, idempotency_key) already exists.
3. Build the envelope, compute the hash, INSERT into deal_events.
4. Apply the event to the previous state, run the finance engine, write deal_versions, upsert deal_current.
5. INSERT an outbox row with topic deal.event_recorded.
6. The caller commits, then enqueues the outbox task (workers.tasks.enqueue_outbox); a Beat sweeper picks up
   anything missed every 10 seconds.

The lock key is the stream's (dealer_group_id, deal_number) rather than deal_id, because the first event
(DEAL_CREATED) must be serialised before the deal row exists.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.db import new_id
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.otel import span
from app.events.canonical import canonical_hash
from app.events.catalog import SCHEMA_VERSION, ActorType, normalise
from app.events.hashing import Envelope
from app.events.models import GENESIS_HASH, Deal, DealCurrent, DealEvent, DealVersion, Outbox
from app.events.projector import Projection, ProjectorEvent, apply, empty_state

LOCK_SQL = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")
TOPIC_EVENT_RECORDED = "deal.event_recorded"

TaxRateLookup = Callable[[str], Decimal]


def no_tax(_: str) -> Decimal:
    return Decimal("0")


@dataclass(frozen=True)
class NewEvent:
    deal_number: str
    event_type: str
    payload: dict[str, Any]
    actor_type: ActorType
    actor_id: str
    source: str
    idempotency_key: str
    occurred_at: datetime
    correlation_id: UUID | None = None
    causation_id: UUID | None = None
    schema_version: int = SCHEMA_VERSION
    customer_initials: str | None = field(default=None)


@dataclass(frozen=True)
class AppendResult:
    event: DealEvent
    created: bool  # False when (source, idempotency_key) already existed
    projection: Projection | None
    outbox_id: int | None


async def _deal_for(
    session: AsyncSession, dealer_group_id: UUID, ev: NewEvent, dealer_id: UUID | None
) -> Deal:
    deal = (
        await session.execute(
            select(Deal).where(Deal.dealer_group_id == dealer_group_id, Deal.deal_number == ev.deal_number)
        )
    ).scalar_one_or_none()
    if deal is not None:
        if ev.event_type == "DEAL_CREATED":
            raise Conflict(f"Deal {ev.deal_number} already exists.")
        return deal
    if ev.event_type != "DEAL_CREATED":
        raise NotFound(f"Deal {ev.deal_number} does not exist; its first event must be DEAL_CREATED.")
    if dealer_id is None:
        raise ValidationFailed("DEAL_CREATED needs a dealer_id that belongs to this dealer group.")
    deal = Deal(id=new_id(), dealer_group_id=dealer_group_id, dealer_id=dealer_id, deal_number=ev.deal_number)
    session.add(deal)
    await session.flush()
    return deal


async def _resolve_dealer(session: AsyncSession, payload: dict[str, Any]) -> UUID | None:
    """DEAL_CREATED.dealer_id must name a dealer visible to this tenant (RLS)."""
    from app.tenancy.models import Dealer

    try:
        dealer_uuid = UUID(str(payload.get("dealer_id")))
    except ValueError:
        return None
    found = (await session.execute(select(Dealer.id).where(Dealer.id == dealer_uuid))).scalar_one_or_none()
    return found


async def _append(
    session: AsyncSession,
    dealer_group_id: UUID,
    ev: NewEvent,
    *,
    tax_rate_for_dealer: TaxRateLookup = no_tax,
) -> AppendResult:
    """Append one catalog event. The session must already have app.dealer_group_id set."""
    try:
        payload = normalise(ev.event_type, ev.payload)
    except Exception as exc:  # pydantic ValidationError or UnknownEventType
        raise ValidationFailed(f"{ev.event_type}: {exc}") from exc

    # 1. one writer per stream
    await session.execute(LOCK_SQL, {"key": f"{dealer_group_id}:{ev.deal_number}"})

    # 2. idempotency, then the stream head
    existing = (
        await session.execute(
            select(DealEvent).where(
                DealEvent.source == ev.source, DealEvent.idempotency_key == ev.idempotency_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return AppendResult(existing, False, None, None)

    dealer_id = await _resolve_dealer(session, payload) if ev.event_type == "DEAL_CREATED" else None
    deal = await _deal_for(session, dealer_group_id, ev, dealer_id)
    head = (
        await session.execute(
            select(DealEvent.seq, DealEvent.hash)
            .where(DealEvent.deal_id == deal.id)
            .order_by(DealEvent.seq.desc())
            .limit(1)
        )
    ).one_or_none()
    seq = (head.seq + 1) if head else 1
    prev_hash = head.hash if head else GENESIS_HASH

    # 3. envelope, hash, insert (recorded_at is set here, inside the transaction, so it is hashed)
    recorded_at = clock.now()
    envelope = Envelope(
        deal_id=deal.id, seq=seq, event_type=ev.event_type, schema_version=ev.schema_version,
        occurred_at=ev.occurred_at, recorded_at=recorded_at, actor_type=ev.actor_type, actor_id=ev.actor_id,
        source=ev.source, payload=payload, prev_hash=prev_hash,
    )  # fmt: skip
    row = DealEvent(
        id=new_id(), deal_id=deal.id, dealer_group_id=dealer_group_id, seq=seq, event_type=ev.event_type,
        schema_version=ev.schema_version, payload=payload, actor_type=ev.actor_type, actor_id=ev.actor_id,
        source=ev.source, idempotency_key=ev.idempotency_key, correlation_id=ev.correlation_id,
        causation_id=ev.causation_id, occurred_at=ev.occurred_at, recorded_at=recorded_at, prev_hash=prev_hash,
        hash=envelope.hash(),
    )  # fmt: skip
    session.add(row)
    await session.flush()

    # 4. projection
    previous = (
        await session.execute(
            select(DealVersion.state)
            .where(DealVersion.deal_id == deal.id)
            .order_by(DealVersion.seq.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if previous is None:
        dealer_key = str(payload.get("dealer_id", deal.dealer_id))
        previous = empty_state(tax_rate_for_dealer(dealer_key))
    projection = apply(previous, ProjectorEvent(seq, ev.event_type, payload, ev.occurred_at, str(row.id)))
    session.add(
        DealVersion(
            deal_id=deal.id, seq=seq, dealer_group_id=dealer_group_id, event_id=row.id,
            version_no=projection.version_no, state=projection.state, computed=dict(projection.computed),
            state_hash=canonical_hash(projection.state),
        )
    )  # fmt: skip
    await session.execute(_upsert_current(deal, dealer_group_id, projection, row.hash))
    if ev.event_type == "CUSTOMER_ATTACHED":
        deal.customer_initials = projection.state["customer_initials"]

    # 5. outbox
    outbox = Outbox(
        topic=TOPIC_EVENT_RECORDED,
        dealer_group_id=dealer_group_id,
        payload={"event_id": str(row.id), "deal_id": str(deal.id), "seq": seq, "event_type": ev.event_type},
    )
    session.add(outbox)
    await session.flush()
    return AppendResult(row, True, projection, outbox.id)


def current_values(deal: Deal, dealer_group_id: UUID, p: Projection, head_hash: str) -> dict[str, Any]:
    s, c = p.state, p.computed
    fin = s["finance"]

    def dec(v: str | None) -> Decimal | None:
        return Decimal(v) if v is not None else None

    return {
        "deal_id": deal.id,
        "dealer_group_id": dealer_group_id,
        "dealer_id": deal.dealer_id,
        "deal_number": deal.deal_number,
        "customer_initials": s["customer_initials"],
        "status": s["status"],
        "vehicle": s["vehicle"],
        "vehicle_price": dec(s["vehicle_price"]),
        "total_price": dec(c["total_price"]),
        "down_payment": dec(fin["down_payment"]),
        "amount_financed": dec(c["amount_financed"]),
        "monthly_payment": dec(c["monthly_payment"]),
        "total_of_payments": dec(c["total_of_payments"]),
        "apr": dec(fin["apr"]),
        "term_months": fin["term_months"],
        "products": [
            {
                "product_id": pid,
                "product_type": prod["product_type"],
                "provider": prod["provider"],
                "price": prod["price"],
            }
            for pid, prod in sorted(s["products"].items())
        ],
        "price_accepted_at": _ts(s["price_accepted"]),
        "contracted_at": _ts(s["contract"]),
        "last_seq": s["last_seq"],
        "head_hash": head_hash,
    }


def _ts(part: dict[str, Any] | None) -> datetime | None:
    return datetime.fromisoformat(part["at"].replace("Z", "+00:00")) if part else None


def _upsert_current(deal: Deal, dealer_group_id: UUID, p: Projection, head_hash: str) -> Any:
    values = current_values(deal, dealer_group_id, p, head_hash)
    stmt = pg_insert(DealCurrent).values(**values)
    updatable = {k: stmt.excluded[k] for k in values if k not in ("deal_id", "dealer_group_id")}
    return stmt.on_conflict_do_update(index_elements=[DealCurrent.deal_id], set_=updatable)


async def append(
    session: AsyncSession, dealer_group_id: UUID, ev: NewEvent, *, tax_rate_for_dealer: TaxRateLookup = no_tax
) -> AppendResult:
    """Append one event (spec 5.2) inside a custom span: events.append with deal number, seq and event type."""
    with span("events.append", deal_number=ev.deal_number, event_type=ev.event_type) as sp:
        result = await _append(session, dealer_group_id, ev, tax_rate_for_dealer=tax_rate_for_dealer)
        sp.set_attribute("seq", result.event.seq)
        return result
