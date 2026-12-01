"""Celery tasks. Later phases add RegWatch, validation and ML tasks here."""

from __future__ import annotations

import structlog
from sqlalchemy import select

from app.core.db import sync_tenant_session
from app.workers.celery_app import celery_app
from app.workers.outbox import due_ids, process_one

log = structlog.get_logger(__name__)


@celery_app.task(name="workers.ping")
def ping() -> str:
    """Round-trip check for the worker and broker."""
    return "pong"


@celery_app.task(name="outbox.process")
def outbox_process(outbox_id: int) -> bool:
    with sync_tenant_session(None) as session:
        return process_one(session, outbox_id)


@celery_app.task(name="outbox.sweep")
def outbox_sweep() -> int:
    """Every 10 seconds: anything the post-commit enqueue missed."""
    handled = 0
    with sync_tenant_session(None) as session:
        ids = due_ids(session)
    for oid in ids:
        with sync_tenant_session(None) as session:
            handled += int(process_one(session, oid))
    return handled


@celery_app.task(name="events.checkpoint")
def events_checkpoint() -> int:
    """Every 15 minutes: one Merkle checkpoint per dealer group with new events."""
    from app.events.checkpoints import write_checkpoint
    from app.tenancy.models import DealerGroup

    with sync_tenant_session(None) as session:
        groups = list(session.execute(select(DealerGroup.id)).scalars())
    written = 0
    for gid in groups:
        with sync_tenant_session(gid) as session:
            written += int(write_checkpoint(session, gid) is not None)
    return written


def enqueue_outbox(outbox_id: int | None) -> None:
    """Called after the append transaction commits. A broker outage is not an error: the sweeper retries."""
    if outbox_id is None:
        return
    try:
        outbox_process.apply_async(args=(outbox_id,))
    except Exception as exc:
        log.warning("outbox_enqueue_failed", outbox_id=outbox_id, error=type(exc).__name__)
