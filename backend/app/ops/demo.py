"""Offline demo commands (spec 14.4): `make replay-demo` and `make tamper-demo`.

replay   runs ca_cars_act (queues the CARS Act subdivisions, then drafts them here, so no worker is needed) and
         ftc_cars_withdrawal (the seeded draft citing the withdrawn FTC rule). Use REGWATCH_MODE=replay and
         LLM_CACHE_MODE=read so nothing touches the network.
tamper   as the owner role, lifts the append-only guard for one statement, changes one payload of the hero deal, verifies
         the chain (which names the broken seq), then puts the original payload back and verifies again.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.events.integrity import verify_deal_sync
from app.events.models import Deal, DealEvent, Outbox
from app.regwatch import scenarios
from app.workers.outbox import process_one

HERO = "DT-10482"


@dataclass
class ReplayReport:
    lines: list[str] = field(default_factory=list)


def replay(session: Session) -> ReplayReport:
    import app.regwatch.handlers  # noqa: F401  (registers the drafting handler for process_one)
    from app.regwatch.handlers import eval_session

    out = ReplayReport()
    first = scenarios.ca_cars_act(session)
    out.lines.append(f"ca_cars_act: {first.queued_sections} sections queued {' '.join(first.notes)}".strip())
    session.flush()
    ids = [r for r in session.execute(select(Outbox.id).where(Outbox.topic == "regwatch.sections_ready",
                                                               Outbox.processed_at.is_(None))).scalars()]  # fmt: skip
    drafts = text("SELECT status, count(*) FROM rule_versions WHERE origin = 'ai_draft' GROUP BY status")
    before = dict(session.execute(drafts).tuples().all())
    for oid in ids:
        process_one(session, oid)
    after = dict(session.execute(drafts).tuples().all())
    made = {k: v - before.get(k, 0) for k, v in after.items() if v - before.get(k, 0)}
    summary = (
        ", ".join(f"{n} {k}" for k, n in sorted(made.items())) or "none (see the drafting warnings above)"
    )
    out.lines.append(
        f"ca_cars_act: {len(ids)} sections processed; new AI drafts: {summary} (GET /api/v1/regwatch/inbox)"
    )
    second = scenarios.ftc_cars_withdrawal(session, eval_session=eval_session)
    out.lines.append(
        f"ftc_cars_withdrawal: seeded draft {second.version_id} is {second.status}; {' '.join(second.notes)}"
    )
    out.lines.append("Approving it answers: Cannot activate: cited document is withdrawn.")
    return out


def tamper(session: Session, seq: int = 5) -> list[str]:
    deal = session.execute(select(Deal).where(Deal.deal_number == HERO)).scalars().first()
    if deal is None:
        return [f"{HERO} is not loaded; run `make seed` first."]
    ev = session.execute(
        select(DealEvent).where(DealEvent.deal_id == deal.id, DealEvent.seq == seq)
    ).scalar_one()
    original: dict[str, Any] = copy.deepcopy(ev.payload)
    changed = copy.deepcopy(original)
    key = next((k for k in ("vehicle_price", "total_price", "apr", "price") if k in changed), None)
    changed[key or "tampered"] = "1.00" if key else True
    lines = [f"Changing {HERO} event {seq} ({ev.event_type}) field {key or 'tampered'} as a superuser would."]

    def write(payload: dict[str, Any]) -> None:
        session.execute(text("ALTER TABLE deal_events DISABLE TRIGGER trg_deal_events_append_only"))
        session.execute(text("UPDATE deal_events SET payload = CAST(:p AS jsonb) WHERE id = :i"),
                        {"p": json.dumps(payload), "i": str(ev.id)})  # fmt: skip
        session.execute(text("ALTER TABLE deal_events ENABLE TRIGGER trg_deal_events_append_only"))
        session.expire_all()

    write(changed)
    broken = verify_deal_sync(session, deal.id)
    lines.append(f"Verify: {broken.status}; first broken seq {broken.first_bad_seq} ({broken.reason})")
    write(original)
    fixed = verify_deal_sync(session, deal.id)
    lines.append(f"Original payload restored. Verify: {fixed.status}, {fixed.checked} events checked.")
    return lines
