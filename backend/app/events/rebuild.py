"""Rebuild the derived tables (deal_versions, deal_current) from deal_events (spec 4: tables marked [derived]).

With check_only, nothing is written and every difference is reported, which is how "rebuild-projections
reproduces deal_versions and deal_current exactly" is checked (spec 16). Runs as dealtrace_owner."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.events.canonical import canonical_hash
from app.events.models import Deal, DealCurrent, DealEvent, DealVersion
from app.events.projector import ProjectorEvent, replay
from app.events.store import current_values


@dataclass
class RebuildReport:
    deals: int = 0
    versions: int = 0
    mismatches: list[str] = field(default_factory=list)


def rebuild(session: Session, *, check_only: bool, deal_ids: list[UUID] | None = None) -> RebuildReport:
    report = RebuildReport()
    stmt = select(Deal).order_by(Deal.dealer_group_id, Deal.deal_number)
    if deal_ids:
        stmt = stmt.where(Deal.id.in_(deal_ids))
    for deal in session.execute(stmt).scalars():
        events = list(
            session.execute(
                select(DealEvent).where(DealEvent.deal_id == deal.id).order_by(DealEvent.seq)
            ).scalars()
        )
        if not events:
            continue
        old = {
            v.seq: v
            for v in session.execute(select(DealVersion).where(DealVersion.deal_id == deal.id)).scalars()
        }
        # The tax rate is captured in the first state, so a rebuild never depends on today's configuration.
        tax = Decimal(old[1].state["tax_rate"]) if 1 in old else Decimal("0")
        projections = replay(
            [ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at, str(e.id)) for e in events], tax
        )
        report.deals += 1
        report.versions += len(projections)
        for e, p in zip(events, projections, strict=True):
            prior = old.get(e.seq)
            if prior is None:
                report.mismatches.append(f"{deal.deal_number} seq {e.seq}: version row missing")
            elif (
                prior.state_hash != canonical_hash(p.state)
                or prior.computed != p.computed
                or prior.version_no != p.version_no
            ):
                diff = sorted(
                    k for k in set(prior.state) | set(p.state) if prior.state.get(k) != p.state.get(k)
                )
                part = (
                    f"state keys {diff}"
                    if diff
                    else ("computed" if prior.computed != p.computed else "version_no")
                )
                report.mismatches.append(
                    f"{deal.deal_number} seq {e.seq}: stored projection differs ({part})"
                )
        if check_only:
            continue
        session.execute(delete(DealVersion).where(DealVersion.deal_id == deal.id))
        session.execute(delete(DealCurrent).where(DealCurrent.deal_id == deal.id))
        for e, p in zip(events, projections, strict=True):
            session.add(
                DealVersion(
                    deal_id=deal.id, seq=e.seq, dealer_group_id=deal.dealer_group_id, event_id=e.id,
                    version_no=p.version_no, state=p.state, computed=dict(p.computed), state_hash=canonical_hash(p.state),
                )
            )  # fmt: skip
        session.add(
            DealCurrent(**current_values(deal, deal.dealer_group_id, projections[-1], events[-1].hash))
        )
        session.flush()
    return report
