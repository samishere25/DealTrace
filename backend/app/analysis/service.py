"""Deal analysis reads (spec 13.2): version diff, benefit checks, what-if and the dependency graph. All computed from
the stored projections on request; nothing is written."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis import schemas as s
from app.auth.deps import CurrentUser
from app.benefit.verdict import benefit_checks
from app.core.errors import NotFound, ValidationFailed
from app.diff.semantic_diff import semantic_diff, version_diff
from app.events import repository as repo
from app.events.schemas import DealVersionOut
from app.events.service import visible_deal
from app.events.views import EventRow, VersionRow, build_versions
from app.finance.graph import dependency_graph
from app.finance.whatif import what_if
from app.rules.deal_context import benefit_provider
from app.rules.evaluator import PT, facts_from_state


@dataclass(frozen=True)
class Loaded:
    deal_number: str
    events: list[EventRow]
    rows: list[VersionRow]
    versions: list[DealVersionOut]

    def version(self, no: int | None) -> DealVersionOut:
        if not self.versions:
            raise ValidationFailed(f"Deal {self.deal_number} has no agreed version yet.")
        if no is None:
            return self.versions[-1]
        for v in self.versions:
            if v.version == no:
                return v
        raise NotFound(f"Deal {self.deal_number} has no version {no}.")

    def last_row_of(self, no: int) -> VersionRow:
        return [r for r in self.rows if r.version_no == no][-1]


async def _load(session: AsyncSession, user: CurrentUser, deal_number: str) -> Loaded:
    _, deal = await visible_deal(session, user, deal_number)
    deal_id: UUID = deal.id
    events = (await repo.events_for(session, [deal_id]))[deal_id]
    rows = (await repo.versions_for(session, [deal_id]))[deal_id]
    return Loaded(deal_number, events, rows, build_versions(rows, {e.seq: e for e in events}))


async def diff(
    session: AsyncSession, user: CurrentUser, deal_number: str, frm: int | None, to: int | None
) -> s.VersionDiffOut:
    d = await _load(session, user, deal_number)
    a, b = d.version(frm or 1), d.version(to)
    out = version_diff(a, b, deal_number)
    base, target = d.last_row_of(a.version), d.last_row_of(b.version)
    changes = semantic_diff(base.state, target.state, versions=[(r.seq, r.state) for r in d.rows],
                            event_ids={e.seq: e.id for e in d.events})  # fmt: skip
    out["semantic_changes"] = [c.as_dict() for c in changes]
    return s.VersionDiffOut.model_validate(out)


async def benefit(session: AsyncSession, user: CurrentUser, deal_number: str) -> list[s.BenefitCheckOut]:
    d = await _load(session, user, deal_number)
    if not d.rows:
        return []
    last = d.rows[-1]
    created = d.events[0].occurred_at if d.events else None
    facts = facts_from_state(last.state, "CA", created)
    on_at = facts.contract_signed_at or (d.events[-1].occurred_at if d.events else None)
    if on_at is None:
        return []
    provider = benefit_provider(last.state, last.computed, on_at.astimezone(PT).date())
    return [
        s.BenefitCheckOut.model_validate(c)
        for c in benefit_checks(deal_number, last.state, last.computed, provider)
    ]


async def whatif(
    session: AsyncSession, user: CurrentUser, deal_number: str, body: s.WhatIfRequest
) -> s.WhatIfOut:
    d = await _load(session, user, deal_number)
    v = d.version(body.version)
    codes = {p.code for p in v.products}
    unknown = sorted(set(body.remove_products) - codes)
    if unknown:
        raise ValidationFailed(f"Version {v.version} has no product {', '.join(unknown)}.")
    try:
        result: dict[str, Any] = what_if(v, remove_products=body.remove_products, term_months=body.term_months,
                                         apr=Decimal(body.apr) if body.apr is not None else None)  # fmt: skip
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    return s.WhatIfOut.model_validate(result)


async def graph(
    session: AsyncSession, user: CurrentUser, deal_number: str, frm: int | None, to: int | None
) -> s.DependencyGraphOut:
    d = await _load(session, user, deal_number)
    a, b = d.version(frm or 1), d.version(to)
    return s.DependencyGraphOut.model_validate(
        dependency_graph(deal_number, d.versions, a.version, b.version)
    )
