"""Ingestion (POST /ingest/events) and the deal read API (spec 13.1, 13.2)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import ApiClientPrincipal, CurrentUser
from app.auth.permissions import Action
from app.core import clock
from app.core.db import tenant_session
from app.core.errors import AppError, NotFound
from app.events import repository as repo
from app.events.integrity import verify_events
from app.events.models import Deal, DealCurrent, DealEvent
from app.events.schemas import (
    DealEventOut,
    DealList,
    DealOut,
    IngestEvent,
    IngestResponse,
    IngestResult,
    IntegrityOut,
)
from app.events.store import NewEvent, append
from app.events.views import build_deal, build_versions, event_out
from app.finance.tax import rates_by_dealer_name
from app.tenancy.models import Dealer

log = structlog.get_logger(__name__)


# --- ingestion -------------------------------------------------------------------------------------


async def _tax_lookup(dealer_group_id: UUID) -> dict[str, Decimal]:
    rates = rates_by_dealer_name()
    async with tenant_session(dealer_group_id) as s:
        rows = (await s.execute(select(Dealer.id, Dealer.name))).all()
    return {str(r.id): rates.get(r.name, Decimal("0")) for r in rows}


async def ingest(client: ApiClientPrincipal, events: list[IngestEvent]) -> IngestResponse:
    """Each event is its own transaction, so one bad event never rolls back the others. The outbox rows are
    enqueued once the batch is stored, in a worker thread: the broker client blocks, and the event loop must not."""
    from app.workers.tasks import enqueue_outbox_many

    taxes = await _tax_lookup(client.dealer_group_id)
    results: list[IngestResult] = []
    outbox_ids: list[int | None] = []
    for i, e in enumerate(events):
        ev = NewEvent(
            deal_number=e.deal_number, event_type=e.event_type, payload=e.payload, actor_type=e.actor_type,
            actor_id=e.actor_id, source=e.source or client.name, idempotency_key=e.idempotency_key,
            occurred_at=e.occurred_at, schema_version=e.schema_version,
            correlation_id=UUID(e.correlation_id) if e.correlation_id else None,
            causation_id=UUID(e.causation_id) if e.causation_id else None,
        )  # fmt: skip
        try:
            async with tenant_session(client.dealer_group_id) as s:
                res = await append(
                    s, client.dealer_group_id, ev, tax_rate_for_dealer=lambda d: taxes.get(d, Decimal("0"))
                )
            outbox_ids.append(res.outbox_id)
            results.append(
                IngestResult(
                    index=i, idempotency_key=e.idempotency_key, status="created" if res.created else "duplicate",
                    deal_id=str(res.event.deal_id), event_id=str(res.event.id), seq=res.event.seq,
                )
            )  # fmt: skip
        except AppError as exc:
            results.append(
                IngestResult(index=i, idempotency_key=e.idempotency_key, status="error", error=exc.message)
            )
        except ValueError as exc:
            results.append(
                IngestResult(index=i, idempotency_key=e.idempotency_key, status="error", error=str(exc)[:500])
            )
    if any(x is not None for x in outbox_ids):
        await asyncio.to_thread(enqueue_outbox_many, outbox_ids)
    created = sum(r.status == "created" for r in results)
    dupes = sum(r.status == "duplicate" for r in results)
    errors = sum(r.status == "error" for r in results)
    log.info("ingest_batch", client=client.name, created=created, duplicates=dupes, errors=errors)
    return IngestResponse(created=created, duplicates=dupes, errors=errors, results=results)


# --- deal reads ------------------------------------------------------------------------------------


async def deals_out(session: AsyncSession, typed: Sequence[tuple[DealCurrent, Deal]]) -> list[DealOut]:
    ids = [d.id for _, d in typed]
    events = await repo.events_for(session, ids)
    versions = await repo.versions_for(session, ids)
    refunds = await repo.refund_exposures(session, ids)
    nets = await repo.net_refund_exposures(session, ids)
    out = []
    for cur, deal in typed:
        ev = events[deal.id]
        rows = versions[deal.id]
        out.append(
            build_deal(
                deal_number=deal.deal_number, dealer_id=str(deal.dealer_id), customer_initials=cur.customer_initials,
                status=cur.status, open_findings=cur.open_findings, priority_score=cur.priority_score,
                refund_exposure=refunds[deal.id], net=nets[deal.id], state=rows[-1].state, events=ev,
                versions=build_versions(rows, {e.seq: e for e in ev}),
            )
        )  # fmt: skip
    return out


async def list_deals(
    session: AsyncSession,
    user: CurrentUser,
    *,
    dealer_id: UUID | None,
    statuses: list[str] | None,
    q: str | None,
    sort: str,
    direction: str,
    page: int,
    page_size: int,
) -> DealList:
    scope = user.dealer_scope(Action.READ)
    pairs, total = await repo.list_deals(
        session, dealer_id=dealer_id, statuses=statuses, q=q, scope=scope, sort=sort,
        descending=direction != "asc", page=page, page_size=page_size,
    )  # fmt: skip
    items = await deals_out(session, pairs)
    scanned = await repo.count_deals(session, scope, dealer_id)
    return DealList(
        items=items, total=total, page=page, page_size=page_size, total_scanned=scanned, flagged_total=scanned
    )


async def visible_deal(
    session: AsyncSession, user: CurrentUser, deal_number: str
) -> tuple[DealCurrent, Deal]:
    found = await repo.deal_by_number(session, deal_number)
    scope = user.dealer_scope(Action.READ)
    if found is None or (scope is not None and found[1].dealer_id not in scope):
        raise NotFound(f"Deal {deal_number} was not found.")
    return found


async def get_deal(session: AsyncSession, user: CurrentUser, deal_number: str) -> DealOut:
    pair = await visible_deal(session, user, deal_number)
    return (await deals_out(session, [pair]))[0]


async def deal_events(session: AsyncSession, user: CurrentUser, deal_number: str) -> list[DealEventOut]:
    _, deal = await visible_deal(session, user, deal_number)
    deal_id: UUID = deal.id
    events = (await repo.events_for(session, [deal_id]))[deal_id]
    version_at = {r.seq: r.version_no for r in (await repo.versions_for(session, [deal_id]))[deal_id]}
    return [event_out(e, deal_number, version_at.get(e.seq, 0)) for e in events]


async def deal_integrity(session: AsyncSession, user: CurrentUser, deal_number: str) -> IntegrityOut:
    _, deal = await visible_deal(session, user, deal_number)
    rows = (
        (await session.execute(select(DealEvent).where(DealEvent.deal_id == deal.id).order_by(DealEvent.seq)))
        .scalars()
        .all()
    )
    r = verify_events(rows)
    return IntegrityOut(
        deal_id=deal_number, status=r.status, valid=r.status == "verified", checked=r.checked,
        head_hash=r.head_hash if r.status == "verified" else None, first_bad_seq=r.first_bad_seq,
        expected_hash=r.expected_hash, stored_hash=r.stored_hash, reason=r.reason, verified_at=clock.now(),
    )  # fmt: skip
