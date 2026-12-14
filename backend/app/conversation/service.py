"""Running one conversation check and reading the results back.

The order is always the same: get the words, find the claims, ask the record about each one, store what was found.
The audio never reaches storage and the transcript's SHA-256 goes in the hash-chained audit log, so a transcript
that is edited after the fact stops matching the entry that recorded it.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import service as audit
from app.auth.deps import CurrentUser
from app.auth.models import User
from app.conversation import claims as claim_extraction
from app.conversation import timing
from app.conversation.checks import Checked, check
from app.conversation.models import ConversationClaim, ConversationRecording
from app.conversation.schemas import CheckOut, ClaimOut, RecordingOut, RecordingSummary
from app.core.config import get_settings
from app.core.db import new_id
from app.core.errors import NotFound, ValidationFailed
from app.events.models import Deal, DealEvent
from app.events.projector import ProjectorEvent
from app.events.service import visible_deal
from app.regwatch import llm
from app.rules import deal_context

log = structlog.get_logger(__name__)

SEVERITY_ORDER = {"critical": 3, "high": 2, "medium": 1, "low": 0}
# A line that starts "Name:" is a speaker label, so the transcript already says who spoke.
SPEAKER_LINE = re.compile(r"^\s*[A-Za-z][\w &/'-]{0,30}\s*:", re.MULTILINE)


def transcript_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def speaker_attribution(transcript: str) -> str:
    return "provided" if len(SPEAKER_LINE.findall(transcript)) >= 2 else "model"


async def _deal_state(session: AsyncSession, deal_id: UUID) -> tuple[dict[str, Any], dict[str, Any]]:
    """The projected state and computed figures of the deal, as the rules see them."""
    rows = await session.execute(
        select(DealEvent).where(DealEvent.deal_id == deal_id).order_by(DealEvent.seq)
    )
    events = [
        ProjectorEvent(e.seq, e.event_type, e.payload, e.occurred_at, str(e.id)) for e in rows.scalars()
    ]
    if not events:
        raise ValidationFailed(
            "This deal has no events yet, so there is nothing to check the conversation against."
        )
    ctx, _ = deal_context.build(events)
    return ctx.state, dict(ctx.computed)


CONSENT_NEEDED = (
    "Confirm that every party in the conversation agreed to be recorded. California needs the consent of everyone "
    "in a confidential conversation before it is recorded, so DealTrace checks only consented recordings."
)


def require_consent(confirmed: bool) -> None:
    if not confirmed:
        raise ValidationFailed(CONSENT_NEEDED)


def _claim_row(recording: ConversationRecording, result: Checked) -> ConversationClaim:
    c = result.claim
    at = timing.time_at(recording.segments, c.quote_start)
    return ConversationClaim(
        id=new_id(),
        recording_id=recording.id,
        dealer_group_id=recording.dealer_group_id,
        claim_type=c.claim_type,
        speaker=c.speaker,
        quote=c.quote,
        quote_start=c.quote_start,
        quote_time_s=Decimal(str(at)) if at is not None else None,
        subject=c.subject,
        spoken_value=c.spoken_value,
        record_value=result.record_value,
        verdict=result.verdict,
        severity=result.severity,
        lane=result.lane,
        label=result.label,
        rule_key=result.rule_key,
        citation=result.citation,
        explanation=result.explanation,
        evidence=result.evidence,
    )


async def run_check(
    session: AsyncSession,
    user: CurrentUser,
    deal_number: str,
    *,
    transcript: str,
    source: str,
    recorded_at: datetime | None = None,
    audio_sha256: str | None = None,
    audio_filename: str | None = None,
    duration_s: float | None = None,
    language: str | None = None,
    transcribe_model: str | None = None,
    consent_confirmed: bool = False,
    audio_segments: list[dict[str, object]] | None = None,
) -> CheckOut:
    """Check one conversation against one deal and store what was found. Needs all-party consent confirmed."""
    require_consent(consent_confirmed)
    _, deal = await visible_deal(session, user, deal_number)
    text = transcript.strip()
    if len(text) < 20:
        raise ValidationFailed("The transcript is too short to check.")
    state, computed = await _deal_state(session, deal.id)

    settings = get_settings()
    found, model_used = claim_extraction.extract(
        text, chat=llm.chat_from_settings(), mode=settings.llm_cache_mode, model=settings.groq_chat_model
    )
    results = [check(c, state, computed) for c in found]

    recording = ConversationRecording(
        id=new_id(),
        dealer_group_id=deal.dealer_group_id,
        deal_id=deal.id,
        source=source,
        status="analysed",
        audio_sha256=audio_sha256,
        audio_filename=audio_filename,
        duration_s=duration_s,
        language=language,
        transcript=text,
        transcript_sha256=transcript_sha(text),
        speaker_attribution=speaker_attribution(text),
        transcribe_model=transcribe_model,
        claims_model=model_used,
        recorded_at=recorded_at,
        consent_confirmed=True,
        segments=timing.whisper_segments(audio_segments, text)
        if source == "audio"
        else timing.stamped_segments(text),
        created_by=user.id,
    )
    session.add(recording)
    await session.flush()
    rows = [_claim_row(recording, r) for r in results]
    session.add_all(rows)

    contradicted = sum(1 for r in results if r.verdict == "contradicted")
    await audit.append(
        session,
        audit.AuditEntry(
            action="Conversation checked",
            actor_type="user",
            actor_id=str(user.id),
            dealer_group_id=deal.dealer_group_id,
            entity_type="conversation_recording",
            entity_id=recording.id,
            after={
                "deal_number": deal_number,
                "source": source,
                "transcript_sha256": recording.transcript_sha256,
                "audio_sha256": audio_sha256,
                "claims": len(rows),
                "contradicted": contradicted,
                "consent_confirmed": True,
            },
        ),
    )
    await session.flush()
    log.info("conversation_checked", deal=deal_number, claims=len(rows), contradicted=contradicted)
    return _out(recording, rows, deal_number, user.display_name)


def _claim_out(row: ConversationClaim) -> ClaimOut:
    return ClaimOut(
        id=str(row.id),
        claim_type=row.claim_type,
        speaker=row.speaker,
        quote=row.quote,
        quote_start=row.quote_start,
        quote_time_s=float(row.quote_time_s) if row.quote_time_s is not None else None,
        subject=row.subject,
        spoken_value=row.spoken_value,
        record_value=row.record_value,
        verdict=row.verdict,
        severity=row.severity,
        lane=row.lane,
        label=row.label,
        rule_key=row.rule_key,
        citation=row.citation,
        explanation=row.explanation,
        evidence=row.evidence or {},
    )


def _out(
    recording: ConversationRecording, rows: list[ConversationClaim], deal_number: str, who: str | None
) -> CheckOut:
    claims = [_claim_out(r) for r in rows]
    claims.sort(key=lambda c: (-SEVERITY_ORDER.get(c.severity, 0), c.quote_start or 0))
    return CheckOut(
        recording=RecordingOut(
            id=str(recording.id),
            deal_number=deal_number,
            source=recording.source,
            status=recording.status,
            transcript=recording.transcript,
            transcript_sha256=recording.transcript_sha256,
            audio_sha256=recording.audio_sha256,
            audio_filename=recording.audio_filename,
            duration_s=float(recording.duration_s) if recording.duration_s is not None else None,
            language=recording.language,
            speaker_attribution=recording.speaker_attribution,
            transcribe_model=recording.transcribe_model,
            claims_model=recording.claims_model,
            recorded_at=recording.recorded_at,
            created_at=recording.created_at,
            created_by_name=who,
            consent_confirmed=recording.consent_confirmed,
            timed=bool(recording.segments),
        ),
        claims=claims,
        contradicted=sum(1 for c in claims if c.verdict == "contradicted"),
        unverifiable=sum(1 for c in claims if c.verdict == "unverifiable"),
        supported=sum(1 for c in claims if c.verdict == "supported"),
        law_lane=sum(1 for c in claims if c.lane == "law"),
        policy_lane=sum(1 for c in claims if c.lane == "policy"),
    )


async def list_for_deal(session: AsyncSession, user: CurrentUser, deal_number: str) -> list[RecordingSummary]:
    """Every conversation checked against this deal, newest first."""
    _, deal = await visible_deal(session, user, deal_number)
    recordings = list(
        (
            await session.execute(
                select(ConversationRecording)
                .where(ConversationRecording.deal_id == deal.id)
                .order_by(ConversationRecording.created_at.desc())
            )
        ).scalars()
    )
    if not recordings:
        return []
    by_recording: dict[UUID, list[ConversationClaim]] = defaultdict(list)
    for row in (
        await session.execute(
            select(ConversationClaim).where(ConversationClaim.recording_id.in_([r.id for r in recordings]))
        )
    ).scalars():
        by_recording[row.recording_id].append(row)
    out = []
    for r in recordings:
        rows = by_recording.get(r.id, [])
        bad = [c for c in rows if c.verdict == "contradicted"]
        out.append(
            RecordingSummary(
                id=str(r.id),
                source=r.source,
                status=r.status,
                created_at=r.created_at,
                recorded_at=r.recorded_at,
                duration_s=float(r.duration_s) if r.duration_s is not None else None,
                claims=len(rows),
                contradicted=len(bad),
                worst_severity=max(
                    (c.severity for c in bad), key=lambda s: SEVERITY_ORDER.get(s, 0), default=None
                ),
            )
        )
    return out


async def get_one(session: AsyncSession, user: CurrentUser, recording_id: str) -> CheckOut:
    """One stored check, with its claims. Row-level security keeps it inside the caller's dealer group."""
    try:
        wanted = UUID(recording_id)
    except ValueError as exc:
        raise NotFound(f"Conversation {recording_id} was not found.") from exc
    recording = (
        (await session.execute(select(ConversationRecording).where(ConversationRecording.id == wanted)))
        .scalars()
        .first()
    )
    if recording is None:
        raise NotFound(f"Conversation {recording_id} was not found.")
    deal = (await session.execute(select(Deal).where(Deal.id == recording.deal_id))).scalars().first()
    if deal is None:
        raise NotFound(f"Conversation {recording_id} was not found.")
    await visible_deal(session, user, deal.deal_number)
    rows = list(
        (
            await session.execute(
                select(ConversationClaim).where(ConversationClaim.recording_id == recording.id)
            )
        ).scalars()
    )
    who = (
        (await session.execute(select(User.display_name).where(User.id == recording.created_by)))
        .scalars()
        .first()
    )
    return _out(recording, rows, deal.deal_number, who)


__all__ = ["get_one", "list_for_deal", "run_check", "speaker_attribution", "transcript_sha"]
