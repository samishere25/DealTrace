"""Transactional outbox processing (spec 5.2, 5.4). Handlers register per topic; later phases add the rule
evaluation for deal.event_recorded and re-evaluation for rule.version_activated. A row is dead after 5 failed
attempts and stays visible for the ops view."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import clock
from app.events.models import Outbox

MAX_ATTEMPTS = 5
log = structlog.get_logger(__name__)

Handler = Callable[[Session, dict[str, Any], UUID | None], None]
HANDLERS: dict[str, Handler] = {}


def handles(topic: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[topic] = fn
        return fn

    return register


def process_one(session: Session, outbox_id: int) -> bool:
    """Process one row if it is due; returns True when it was handled now. Caller commits."""
    row = session.execute(
        select(Outbox).where(Outbox.id == outbox_id).with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if row is None or row.processed_at is not None or row.attempts >= MAX_ATTEMPTS:
        return False
    handler = HANDLERS.get(row.topic)
    try:
        if row.dealer_group_id is not None:
            session.execute(
                text("SELECT set_config('app.dealer_group_id', :g, true)"), {"g": str(row.dealer_group_id)}
            )
        with session.begin_nested():
            if handler is not None:
                handler(session, row.payload, row.dealer_group_id)
        row.processed_at = clock.now()
        return True
    except Exception as exc:
        row.attempts += 1
        row.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        row.available_at = clock.now() + timedelta(seconds=2 ** min(row.attempts, 8))
        log.warning("outbox_failed", outbox_id=outbox_id, topic=row.topic, attempts=row.attempts)
        return False


def due_ids(session: Session, limit: int = 500) -> list[int]:
    return list(
        session.execute(
            select(Outbox.id)
            .where(
                Outbox.processed_at.is_(None),
                Outbox.attempts < MAX_ATTEMPTS,
                Outbox.available_at <= clock.now(),
            )
            .order_by(Outbox.id)
            .limit(limit)
        ).scalars()
    )
