"""Dealer listing scoped to what the caller may read (F&I managers: their own dealers)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import CurrentUser
from app.auth.permissions import Action
from app.tenancy import repository as repo
from app.tenancy.schemas import DealerOut


async def dealers_for(session: AsyncSession, user: CurrentUser) -> list[DealerOut]:
    rows = await repo.list_dealers(session, user.dealer_scope(Action.READ))
    return [
        DealerOut(id=str(d.id), name=d.name, city=d.city or "", state=d.state_code, group=group)
        for d, group in rows
    ]
