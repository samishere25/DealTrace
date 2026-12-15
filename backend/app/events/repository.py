"""Deal read queries. Every query runs in a tenant session, so RLS limits rows to the caller's group."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.events.models import Deal, DealCurrent, DealEvent, DealVersion
from app.events.views import EventRow, VersionRow
from app.review.exposure import Claim, NetExposure, net_exposure

SORTS = {
    "risk_score": DealCurrent.priority_score,
    "deal_date": Deal.created_at,
    "open_findings": DealCurrent.open_findings,
    "refund_exposure": DealCurrent.priority_score,  # refined in phase 7 when findings carry exposure
    "customer_exposure": DealCurrent.total_of_payments,
}
STATUS_FILTER = {
    "On hold": DealCurrent.status.in_(("cancelled", "unwound")),
    "In review": and_(DealCurrent.status.notin_(("cancelled", "unwound")),
                      or_(DealCurrent.open_findings > 0, DealCurrent.status != "contracted")),
    "Ready to fund": and_(DealCurrent.status == "contracted", DealCurrent.open_findings == 0),
    "Funded": DealCurrent.status == "funded",  # no funding events in v1: always empty
}  # fmt: skip


def _filtered(
    stmt: Select[tuple[DealCurrent, Deal]],
    *, dealer_id: UUID | None, statuses: list[str] | None, q: str | None, scope: frozenset[UUID] | None,
) -> Select[tuple[DealCurrent, Deal]]:  # fmt: skip
    if scope is not None:
        stmt = stmt.where(DealCurrent.dealer_id.in_(scope))
    if dealer_id is not None:
        stmt = stmt.where(DealCurrent.dealer_id == dealer_id)
    if statuses:
        stmt = stmt.where(or_(*(STATUS_FILTER[s] for s in statuses if s in STATUS_FILTER)))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(DealCurrent.deal_number.ilike(like), DealCurrent.customer_initials.ilike(like),
                DealCurrent.vehicle["vin"].astext.ilike(like), DealCurrent.vehicle["make"].astext.ilike(like),
                DealCurrent.vehicle["model"].astext.ilike(like))
        )  # fmt: skip
    return stmt


async def list_deals(
    session: AsyncSession,
    *,
    dealer_id: UUID | None,
    statuses: list[str] | None,
    q: str | None,
    scope: frozenset[UUID] | None,
    sort: str,
    descending: bool,
    page: int,
    page_size: int,
) -> tuple[Sequence[tuple[DealCurrent, Deal]], int]:
    base = select(DealCurrent, Deal).join(Deal, Deal.id == DealCurrent.deal_id)
    stmt = _filtered(base, dealer_id=dealer_id, statuses=statuses, q=q, scope=scope)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    col = SORTS.get(sort, DealCurrent.priority_score)
    order = col.desc().nulls_last() if descending else col.asc().nulls_first()
    rows = (
        await session.execute(
            stmt.order_by(order, DealCurrent.deal_number).offset((page - 1) * page_size).limit(page_size)
        )
    ).all()
    return [(r[0], r[1]) for r in rows], int(total)


async def count_deals(session: AsyncSession, scope: frozenset[UUID] | None, dealer_id: UUID | None) -> int:
    stmt = select(func.count()).select_from(DealCurrent)
    if scope is not None:
        stmt = stmt.where(DealCurrent.dealer_id.in_(scope))
    if dealer_id is not None:
        stmt = stmt.where(DealCurrent.dealer_id == dealer_id)
    return int((await session.execute(stmt)).scalar_one())


async def deal_by_number(session: AsyncSession, deal_number: str) -> tuple[DealCurrent, Deal] | None:
    row = (
        await session.execute(
            select(DealCurrent, Deal)
            .join(Deal, Deal.id == DealCurrent.deal_id)
            .where(Deal.deal_number == deal_number)
        )
    ).first()
    return (row[0], row[1]) if row else None


async def events_for(session: AsyncSession, deal_ids: Sequence[UUID]) -> dict[UUID, list[EventRow]]:
    out: dict[UUID, list[EventRow]] = {d: [] for d in deal_ids}
    rows = await session.execute(
        select(DealEvent).where(DealEvent.deal_id.in_(deal_ids)).order_by(DealEvent.deal_id, DealEvent.seq)
    )
    for e in rows.scalars():
        out[e.deal_id].append(
            EventRow(
                str(e.id), e.seq, e.event_type, e.occurred_at, e.actor_id, e.payload, e.hash, e.prev_hash
            )
        )
    return out


async def versions_for(session: AsyncSession, deal_ids: Sequence[UUID]) -> dict[UUID, list[VersionRow]]:
    out: dict[UUID, list[VersionRow]] = {d: [] for d in deal_ids}
    rows = await session.execute(
        select(
            DealVersion.deal_id,
            DealVersion.seq,
            DealVersion.version_no,
            DealVersion.state,
            DealVersion.computed,
        )
        .where(DealVersion.deal_id.in_(deal_ids))
        .order_by(DealVersion.deal_id, DealVersion.seq)
    )
    for r in rows:
        out[r.deal_id].append(VersionRow(r.seq, r.version_no, r.state, r.computed))
    return out


async def net_refund_exposures(session: AsyncSession, deal_ids: Sequence[UUID]) -> dict[UUID, NetExposure]:
    """Net exposure per deal: open findings grouped by the dollars their rule card points at (app/review/exposure.py)."""
    from app.review.models import OPEN_LIKE_STATUSES, Finding
    from app.rules.models import RuleVersion

    rows = await session.execute(
        select(
            Finding.deal_id,
            Finding.public_id,
            Finding.exposure_usd,
            RuleVersion.definition["exposure"]["path"].astext,
        )
        .join(RuleVersion, RuleVersion.id == Finding.rule_version_id)
        .where(Finding.deal_id.in_(deal_ids), Finding.status.in_(OPEN_LIKE_STATUSES))
    )
    claims: dict[UUID, list[Claim]] = {d: [] for d in deal_ids}
    for deal_id, public_id, amount, path in rows:
        claims[deal_id].append(Claim(public_id, path, Decimal(amount or 0)))
    return {d: net_exposure(c) for d, c in claims.items()}


async def refund_exposures(session: AsyncSession, deal_ids: Sequence[UUID]) -> dict[UUID, Decimal]:
    """Sum of exposure on open findings (findings arrive in phase 7; until then every deal is 0)."""
    from app.review.models import OPEN_LIKE_STATUSES, Finding

    rows = await session.execute(
        select(Finding.deal_id, func.coalesce(func.sum(Finding.exposure_usd), 0))
        .where(Finding.deal_id.in_(deal_ids), Finding.status.in_(OPEN_LIKE_STATUSES))
        .group_by(Finding.deal_id)
    )
    found = {r[0]: Decimal(r[1]) for r in rows}
    return {d: found.get(d, Decimal("0.00")) for d in deal_ids}
