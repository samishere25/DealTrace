"""Demo reset (spec 13.1 POST /admin/reset): only when APP_ENV is local or demo. Runs as the owner role: removes every
deal and what was derived from it (events, versions, evaluations, findings, reviews, notifications, outbox, impact
results), restarts finding ids at F-2291, then reseeds through the ingestion API like `dealtrace seed`. Users, dealers,
rules, legal documents and the audit log stay; the reset itself is written to the audit log."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.audit import service as audit

# Append-only tables whose truncate guard must be lifted for the cascade (re-enabled in the same transaction).
GUARDED = (
    ("deal_events", "trg_deal_events_no_truncate"),
    ("finding_reviews", "trg_finding_reviews_no_truncate"),
)


def wipe_deals(session: Session, actor_id: UUID) -> dict[str, Any]:
    counts = {t: session.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()  # noqa: S608 (fixed table names)
              for t in ("deals", "deal_events", "findings", "notifications")}  # fmt: skip
    for table, trigger in GUARDED:
        session.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER {trigger}"))
    session.execute(text("TRUNCATE deals, notifications, outbox CASCADE"))
    for table, trigger in GUARDED:
        session.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {trigger}"))
    session.execute(text("ALTER SEQUENCE finding_public_id_seq RESTART WITH 2291"))
    audit.append_sync(session, audit.AuditEntry(action="Demo data reset", actor_type="user", actor_id=str(actor_id),
                                                entity_type="system", after={"removed": counts}))  # fmt: skip
    return counts
