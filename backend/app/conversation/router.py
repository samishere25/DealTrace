"""The F&I conversation checker's routes.

POST /deals/{id}/conversation        a pasted transcript
POST /deals/{id}/conversation/audio  an audio file, transcribed and then dropped
GET  /deals/{id}/conversations       what has been checked against this deal
GET  /conversations/{id}             one stored check with its claims
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.auth.deps import CurrentUser, TenantDb, require
from app.auth.permissions import Action
from app.conversation import service, transcribe
from app.conversation.schemas import CheckIn, CheckOut, RecordingSummary
from app.core.errors import ErrorResponse

router = APIRouter(tags=["conversation"])
Reader = Annotated[CurrentUser, Depends(require(Action.READ))]
# Running a check writes a recording and an audit entry, so it needs more than read.
Checker = Annotated[CurrentUser, Depends(require(Action.ADD_FINDING_NOTES))]
RESP: dict[int | str, dict[str, Any]] = {c: {"model": ErrorResponse} for c in (401, 403, 404, 422)}


@router.post("/deals/{deal_id}/conversation", response_model=CheckOut, responses=RESP)
async def check_transcript(deal_id: str, body: CheckIn, user: Checker, db: TenantDb) -> CheckOut:
    """Check a pasted transcript against this deal's record.

    The model extracts the claims and quotes them; every verdict is decided in code against the stored deal.
    """
    return await service.run_check(
        db, user, deal_id, transcript=body.transcript, source="transcript", recorded_at=body.recorded_at,
        consent_confirmed=body.consent_confirmed,
    )  # fmt: skip


@router.post("/deals/{deal_id}/conversation/audio", response_model=CheckOut, responses=RESP)
async def check_audio(
    deal_id: str,
    user: Checker,
    db: TenantDb,
    file: Annotated[UploadFile, File(description="The F&I room recording")],
    recorded_at: Annotated[datetime | None, Form()] = None,
    consent_confirmed: Annotated[
        bool, Form(description="Every party agreed to be recorded; required")
    ] = False,
) -> CheckOut:
    """Transcribe a recording with Groq Whisper and check it. The audio is never stored: only its SHA-256 is kept.
    Without all-party consent confirmed the audio is refused before it is read or sent anywhere."""
    service.require_consent(consent_confirmed)
    data = await file.read()
    name = file.filename or "recording.m4a"
    transcribe.check_upload(name, data)
    spoken = transcribe.transcribe(name, data)
    return await service.run_check(
        db, user, deal_id,
        transcript=spoken.text, source="audio", recorded_at=recorded_at,
        audio_sha256=spoken.audio_sha256, audio_filename=name, duration_s=spoken.duration_s,
        language=spoken.language, transcribe_model=spoken.model,
        consent_confirmed=consent_confirmed, audio_segments=spoken.segments,
    )  # fmt: skip


@router.get("/deals/{deal_id}/conversations", response_model=list[RecordingSummary], responses=RESP)
async def list_conversations(deal_id: str, user: Reader, db: TenantDb) -> list[RecordingSummary]:
    """Every conversation checked against this deal, newest first."""
    return await service.list_for_deal(db, user, deal_id)


@router.get("/conversations/{recording_id}", response_model=CheckOut, responses=RESP)
async def get_conversation(recording_id: str, user: Reader, db: TenantDb) -> CheckOut:
    """One stored check with its transcript and claims."""
    return await service.get_one(db, user, recording_id)
