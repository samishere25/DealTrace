"""Public ids for audit rows. audit_log stores entity UUIDs; people read F-2295, DT-10482 and rule keys, and the
frontend links to pages by those ids."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.auth.models import User
from app.events.models import Deal
from app.review.models import Finding
from app.review.schemas import AuditEventOut
from app.review.views import audit_out
from app.rules.models import Rule, RuleVersion


async def public_refs(db: AsyncSession, rows: Sequence[AuditLog]) -> dict[UUID, str]:
    """entity UUID -> public id, for the findings, deals, rules, rule versions and people the rows name."""
    by_type: dict[str, set[UUID]] = defaultdict(set)
    for r in rows:
        if r.entity_id and r.entity_type:
            by_type[r.entity_type].add(r.entity_id)
    out: dict[UUID, str] = {}
    if ids := by_type.get("finding"):
        out.update(
            (await db.execute(select(Finding.id, Finding.public_id).where(Finding.id.in_(ids))))
            .tuples()
            .all()
        )
    if ids := by_type.get("deal"):
        out.update(
            (await db.execute(select(Deal.id, Deal.deal_number).where(Deal.id.in_(ids)))).tuples().all()
        )
    if ids := by_type.get("rule"):
        out.update((await db.execute(select(Rule.id, Rule.rule_key).where(Rule.id.in_(ids)))).tuples().all())
    if ids := by_type.get("user"):
        out.update(
            (await db.execute(select(User.id, User.display_name).where(User.id.in_(ids)))).tuples().all()
        )
    if ids := by_type.get("rule_version"):
        q = select(RuleVersion.id, Rule.rule_key, RuleVersion.version_no).join(
            Rule, Rule.id == RuleVersion.rule_id
        )
        out.update(
            {i: f"{key} v{n}" for i, key, n in (await db.execute(q.where(RuleVersion.id.in_(ids)))).tuples()}
        )
    return out


def audit_item(row: AuditLog, refs: dict[UUID, str]) -> AuditEventOut:
    """audit_out with the public id in entity_id (the hash still covers the stored row)."""
    out = audit_out(row)
    if row.entity_id and row.entity_id in refs:
        out.entity_id = refs[row.entity_id]
    return out
