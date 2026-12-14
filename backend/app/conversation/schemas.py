"""Shapes for the F&I conversation checker."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Verdict = Literal["contradicted", "supported", "unverifiable"]
Lane = Literal["law", "policy"]
Speaker = Literal["fi_manager", "customer", "unknown"]


class CheckIn(BaseModel):
    """A transcript typed or pasted in. Audio arrives as multipart instead, on the same route."""

    transcript: str = Field(min_length=20, max_length=200_000)
    recorded_at: datetime | None = None
    consent_confirmed: bool = Field(
        default=False,
        description="Every party agreed to be recorded (California needs all-party consent); required",
    )


class ClaimOut(BaseModel):
    id: str
    claim_type: str
    speaker: Speaker
    quote: str
    quote_start: int | None
    quote_time_s: float | None = Field(description="Seconds into the recording when it was said, when known")
    subject: str | None
    spoken_value: str | None
    record_value: str | None
    verdict: Verdict
    severity: str
    lane: Lane
    label: str
    rule_key: str | None
    citation: str | None
    explanation: str
    evidence: dict[str, Any]


class RecordingOut(BaseModel):
    id: str
    deal_number: str
    source: Literal["audio", "transcript"]
    status: str
    transcript: str
    transcript_sha256: str
    audio_sha256: str | None
    audio_filename: str | None
    duration_s: float | None
    language: str | None
    speaker_attribution: Literal["provided", "model"]
    transcribe_model: str | None
    claims_model: str | None
    recorded_at: datetime | None
    created_at: datetime
    created_by_name: str | None
    consent_confirmed: bool = Field(description="The person who ran the check confirmed all-party consent")
    timed: bool = Field(description="Statements carry times (Whisper segments or [mm:ss] stamps)")


class CheckOut(BaseModel):
    recording: RecordingOut
    claims: list[ClaimOut]
    contradicted: int
    unverifiable: int
    supported: int
    law_lane: int
    policy_lane: int


class RecordingSummary(BaseModel):
    id: str
    source: Literal["audio", "transcript"]
    status: str
    created_at: datetime
    recorded_at: datetime | None
    duration_s: float | None
    claims: int
    contradicted: int
    worst_severity: str | None
