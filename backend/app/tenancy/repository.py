"""Dealer queries. dealers is under RLS, so only the caller's group is ever visible."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import Row, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.tenancy.models import Dealer, DealerGroup


async def list_dealers(
    session: AsyncSession, only: frozenset[UUID] | None
) -> Sequence[Row[tuple[Dealer, str]]]:
    stmt = (
        select(Dealer, DealerGroup.name)
        .join(DealerGroup, DealerGroup.id == Dealer.dealer_group_id)
        .order_by(Dealer.name)
    )
    if only is not None:
        stmt = stmt.where(Dealer.id.in_(only))
    return (await session.execute(stmt)).all()
