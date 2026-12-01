"""Per-deal hash-chain verification (spec 5.4): recompute from seq 1 and report the first broken seq."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.events.hashing import Envelope
from app.events.models import GENESIS_HASH, DealEvent


@dataclass(frozen=True)
class ChainResult:
    status: Literal["verified", "broken"]
    checked: int
    head_hash: str
    first_bad_seq: int | None = None
    expected_hash: str | None = None
    stored_hash: str | None = None
    reason: str | None = None


def verify_events(events: Sequence[DealEvent]) -> ChainResult:
    """Events of one deal in seq order."""
    prev = GENESIS_HASH
    for i, e in enumerate(events, start=1):
        if e.seq != i:
            return ChainResult("broken", i - 1, prev, i, None, None, f"seq {i} is missing")
        if e.prev_hash != prev:
            return ChainResult("broken", i - 1, prev, e.seq, prev, e.prev_hash, "prev_hash does not link")
        expected = Envelope(
            deal_id=e.deal_id, seq=e.seq, event_type=e.event_type, schema_version=e.schema_version,
            occurred_at=e.occurred_at, recorded_at=e.recorded_at, actor_type=e.actor_type, actor_id=e.actor_id,
            source=e.source, payload=e.payload, prev_hash=e.prev_hash,
        ).hash()  # fmt: skip
        if expected != e.hash:
            return ChainResult(
                "broken", i - 1, prev, e.seq, expected, e.hash, "event content does not match its hash"
            )
        prev = e.hash
    return ChainResult("verified", len(events), prev)


def _query(deal_id: UUID):  # type: ignore[no-untyped-def]
    return select(DealEvent).where(DealEvent.deal_id == deal_id).order_by(DealEvent.seq)


async def verify_deal(session: AsyncSession, deal_id: UUID) -> ChainResult:
    events = (await session.execute(_query(deal_id))).scalars().all()
    return verify_events(events)


def verify_deal_sync(session: Session, deal_id: UUID) -> ChainResult:
    return verify_events(session.execute(_query(deal_id)).scalars().all())
