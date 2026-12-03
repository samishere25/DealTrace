"""Outbox handlers for RegWatch (spec 11, 8.2).

regwatch.sections_ready  draft each new or changed level-1 subdivision (e.g. §1784.42(a), with its items as context)
                         and run the validation chain on each draft
legal.status_ended       a cited document became withdrawn, vacated or repealed: a retirement proposal for every
                         active or scheduled version citing it (the system never retires a rule itself)
regwatch.inbox           relayed to the Regulatory inbox stream (Redis channel dealtrace:inbox)
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any
from uuid import UUID

import redis
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import new_id, sync_tenant_session
from app.regwatch import llm
from app.regwatch.drafter import draft_section
from app.regwatch.models import DocumentSection, DocumentVersion
from app.regwatch.validation import TOPIC_INBOX, run_chain
from app.rules.models import RuleCitation, RuleRetirementProposal, RuleVersion
from app.workers.outbox import handles

log = structlog.get_logger(__name__)
INBOX_CHANNEL = "dealtrace:inbox"


def draftable(section: DocumentSection) -> bool:
    """One card per level-1 subdivision: its numbered items travel with it as retrieved context."""
    return section.section_ref.count("(") == 1 and len(section.text.split()) >= 12


def eval_session() -> Any:
    return sync_tenant_session(None, role="eval")


@handles("regwatch.sections_ready")
def on_sections_ready(session: Session, payload: dict[str, Any], dealer_group_id: UUID | None) -> None:
    settings = get_settings()
    chat = llm.chat_from_settings()
    for sid in payload.get("section_ids", []):
        section = session.get(DocumentSection, UUID(sid))
        if section is None or not draftable(section):
            continue
        try:
            # One savepoint per section: a failure loses that section only, never the drafts made before it.
            with session.begin_nested():
                out = draft_section(
                    session,
                    section.id,
                    chat=chat,
                    mode=settings.llm_cache_mode,
                    model=settings.groq_chat_model,
                )
                if out.version_id is not None and out.status == "draft":
                    run_chain(session, out.version_id, eval_session=eval_session)
        except (llm.MissingApiKey, llm.CacheMiss) as exc:
            log.warning("drafting_stopped", reason=exc.message, section=section.section_ref)
            return
        except Exception as exc:  # the model provider refused or failed: skip this section, keep going
            log.warning(
                "section_draft_failed",
                section=section.section_ref,
                error=f"{type(exc).__name__}: {exc}"[:300],
            )
            continue
        log.info("section_drafted", section=section.section_ref, status=out.status, reason=out.reason)


def propose_retirements(
    session: Session, document_id: UUID, to_status: str, effective_on: date
) -> list[RuleRetirementProposal]:
    versions = session.execute(
        select(RuleVersion).join(RuleCitation, RuleCitation.rule_version_id == RuleVersion.id)
        .join(DocumentVersion, DocumentVersion.id == RuleCitation.document_version_id)
        .where(DocumentVersion.document_id == document_id, RuleVersion.status.in_(("active", "scheduled"))).distinct()
    ).scalars().all()  # fmt: skip
    out = []
    for v in versions:
        exists = session.execute(select(RuleRetirementProposal.id).where(
            RuleRetirementProposal.rule_version_id == v.id, RuleRetirementProposal.trigger_document_id == document_id,
            RuleRetirementProposal.status == "pending")).first()  # fmt: skip
        if exists:
            continue
        p = RuleRetirementProposal(id=new_id(), rule_version_id=v.id, trigger_document_id=document_id,
                                   trigger_status=to_status, proposed_effective_to=effective_on)  # fmt: skip
        session.add(p)
        out.append(p)
    session.flush()
    return out


@handles("legal.status_ended")
def on_status_ended(session: Session, payload: dict[str, Any], dealer_group_id: UUID | None) -> None:
    made = propose_retirements(
        session,
        UUID(payload["document_id"]),
        payload["to_status"],
        date.fromisoformat(payload["effective_on"]),
    )
    for p in made:
        _publish({"type": "retirement_proposal", "id": str(p.id), "status": "pending"})


def _publish(data: dict[str, Any]) -> None:
    client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    try:
        client.publish(INBOX_CHANNEL, json.dumps(data))
    finally:
        client.close()


@handles(TOPIC_INBOX)
def on_inbox(session: Session, payload: dict[str, Any], dealer_group_id: UUID | None) -> None:
    _publish({"type": "rule_version", **payload})
