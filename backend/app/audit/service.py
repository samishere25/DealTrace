"""Append-only audit log with one global hash chain (spec 7.3).

hash = SHA-256 over the RFC 8785 canonical JSON of the row's envelope (same scheme as events, spec 5.4).
One global advisory lock serialises writers so the chain never forks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.audit.models import AuditLog
from app.core import clock
from app.core.db import new_id
from app.events.canonical import canonical_hash
from app.events.models import GENESIS_HASH

ActorType = Literal["user", "system", "ai"]
LOCK_SQL = text("SELECT pg_advisory_xact_lock(hashtextextended('dealtrace.audit_log', 0))")
HEAD_SQL = text("SELECT hash FROM audit_log ORDER BY at DESC, id DESC LIMIT 1")


@dataclass(frozen=True)
class AuditEntry:
    action: str
    actor_type: ActorType
    actor_id: str | None
    dealer_group_id: UUID | None = None
    entity_type: str | None = None
    entity_id: UUID | None = None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    request_id: UUID | None = None
    ip: str | None = None


def envelope(row_id: UUID, at: datetime, entry: AuditEntry, prev_hash: str) -> dict[str, Any]:
    return {
        "id": row_id,
        "dealer_group_id": entry.dealer_group_id,
        "at": at,
        "actor_type": entry.actor_type,
        "actor_id": entry.actor_id,
        "action": entry.action,
        "entity_type": entry.entity_type,
        "entity_id": entry.entity_id,
        "before": entry.before,
        "after": entry.after,
        "request_id": entry.request_id,
        "ip": entry.ip,
        "prev_hash": prev_hash,
    }


def _row(entry: AuditEntry, prev_hash: str) -> AuditLog:
    row_id, at = new_id(), clock.now()
    digest = canonical_hash(envelope(row_id, at, entry, prev_hash))
    return AuditLog(
        id=row_id,
        at=at,
        prev_hash=prev_hash,
        hash=digest,
        dealer_group_id=entry.dealer_group_id,
        actor_type=entry.actor_type,
        actor_id=entry.actor_id,
        action=entry.action,
        entity_type=entry.entity_type,
        entity_id=entry.entity_id,
        before=entry.before,
        after=entry.after,
        request_id=entry.request_id,
        ip=entry.ip,
    )


async def append(session: AsyncSession, entry: AuditEntry) -> AuditLog:
    """Write one audit row inside the caller's transaction."""
    await session.execute(LOCK_SQL)
    prev = (await session.execute(HEAD_SQL)).scalar_one_or_none() or GENESIS_HASH
    row = _row(entry, prev)
    session.add(row)
    await session.flush()
    return row


def append_sync(session: Session, entry: AuditEntry) -> AuditLog:
    """Same as append, for Celery tasks and the CLI."""
    session.execute(LOCK_SQL)
    prev = session.execute(HEAD_SQL).scalar_one_or_none() or GENESIS_HASH
    row = _row(entry, prev)
    session.add(row)
    session.flush()
    return row


@dataclass(frozen=True)
class ChainCheck:
    valid: bool
    checked: int
    head_hash: str
    first_bad: UUID | None = None
    reason: str | None = None


def verify_rows(rows: list[AuditLog]) -> ChainCheck:
    """Rows in chain order (at, id). Recomputes every hash and every link."""
    prev = GENESIS_HASH
    for i, r in enumerate(rows):
        entry = AuditEntry(
            action=r.action,
            actor_type=r.actor_type,  # type: ignore[arg-type]
            actor_id=r.actor_id,
            dealer_group_id=r.dealer_group_id,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            before=r.before,
            after=r.after,
            request_id=r.request_id,
            ip=str(r.ip) if r.ip is not None else None,
        )
        if r.prev_hash != prev:
            return ChainCheck(False, i, prev, r.id, "prev_hash does not link to the previous row")
        if canonical_hash(envelope(r.id, r.at, entry, r.prev_hash)) != r.hash:
            return ChainCheck(False, i, prev, r.id, "row content does not match its hash")
        prev = r.hash
    return ChainCheck(True, len(rows), prev)


async def verify(session: AsyncSession) -> ChainCheck:
    rows = list((await session.execute(
        text("SELECT * FROM audit_log ORDER BY at, id")
    )).mappings())  # fmt: skip
    return verify_rows([AuditLog(**dict(r)) for r in rows])
