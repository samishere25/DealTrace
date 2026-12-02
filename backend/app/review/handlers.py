"""Outbox handlers for the findings pipeline (spec 15 phase 7 step 1).

deal.event_recorded      evaluate the deal at that event; a burst of events evaluates once, at the latest one
rule.version_activated   re-evaluate every deal in every dealer group whose date_basis date is on or after the
                         version's effective_from (older deals are never touched)
rules.activate_scheduled daily: scheduled versions whose effective date has come
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.events.models import DealCurrent
from app.events.store import TOPIC_EVENT_RECORDED
from app.review.pipeline import evaluate_deal, live_rules
from app.rules.evaluator import PT
from app.rules.versioning import activate_due
from app.tenancy.models import DealerGroup
from app.workers.outbox import handles

log = structlog.get_logger(__name__)
TOPIC_VERSION_ACTIVATED = "rule.version_activated"


@handles(TOPIC_EVENT_RECORDED)
def on_event_recorded(session: Session, payload: dict[str, Any], dealer_group_id: UUID | None) -> None:
    evaluate_deal(session, UUID(payload["deal_id"]), int(payload["seq"]), only_if_latest=True)


def _set_tenant(session: Session, group_id: UUID) -> None:
    session.execute(text("SELECT set_config('app.dealer_group_id', :g, true)"), {"g": str(group_id)})


@handles(TOPIC_VERSION_ACTIVATED)
def on_version_activated(session: Session, payload: dict[str, Any], dealer_group_id: UUID | None) -> None:
    effective_from = date.fromisoformat(payload["effective_from"])
    groups = [g.id for g in session.execute(select(DealerGroup)).scalars()]
    for group_id in groups:
        _set_tenant(session, group_id)
        rules = live_rules(session, group_id)
        # Only deals still open or contracted on or after effective_from; older deals are never touched.
        deal_ids = [
            c.deal_id
            for c in session.execute(
                select(DealCurrent).where(DealCurrent.dealer_group_id == group_id)
            ).scalars()
            if c.contracted_at is None or c.contracted_at.astimezone(PT).date() >= effective_from
        ]
        n = 0
        for deal_id in deal_ids:
            out = evaluate_deal(session, deal_id, rules=rules)
            n += 1 if out.evaluated else 0
        log.info(
            "rule_reevaluated", dealer_group_id=str(group_id), deals=n, effective_from=str(effective_from)
        )


def activate_scheduled(session: Session) -> int:
    return len(activate_due(session))
