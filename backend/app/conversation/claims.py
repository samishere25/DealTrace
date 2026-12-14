"""Extracting spoken claims from a transcript.

The model's whole job is to find statements and quote them. It returns no verdict: app/conversation/checks.py
decides each one against the deal record. Anything the model returns that is not a known claim type, or whose quote
is not actually in the transcript, is dropped - a claim that cannot be pointed at in the words is not evidence.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

from app.conversation.checks import CLAIM_TYPES, Claim
from app.regwatch import llm

log = structlog.get_logger(__name__)

PROMPT = "conversation_claims_v1"
SYSTEM = "Return JSON only."
SPEAKERS = ("fi_manager", "customer", "unknown")
MAX_CLAIMS = 40
# Transcripts are chatty; this keeps one request inside the model's window with room for the answer.
MAX_TRANSCRIPT_CHARS = 24_000


def _normalise_quote(text: str) -> str:
    """Whitespace-insensitive form, so a quote still matches when the model re-wraps a line."""
    return " ".join(text.split()).casefold()


def _locate(quote: str, transcript: str) -> int | None:
    """Where the quote sits in the transcript, or None when it is not really there."""
    direct = transcript.find(quote)
    if direct >= 0:
        return direct
    flat_quote, flat = _normalise_quote(quote), _normalise_quote(transcript)
    return flat.find(flat_quote) if flat_quote and flat_quote in flat else None


def parse(reply_text: str, transcript: str) -> list[Claim]:
    """Claims the model returned, keeping only well-formed ones whose words are in the transcript."""
    try:
        payload = json.loads(reply_text)
    except json.JSONDecodeError:
        log.info("conversation_claims_unparsable", chars=len(reply_text))
        return []
    raw = payload.get("claims") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []

    out: list[Claim] = []
    for item in raw[:MAX_CLAIMS]:
        if not isinstance(item, dict):
            continue
        claim_type = str(item.get("claim_type") or "").strip()
        quote = str(item.get("quote") or "").strip()
        if claim_type not in CLAIM_TYPES or not quote:
            continue
        at = _locate(quote, transcript)
        if at is None:
            log.info("conversation_claim_dropped", claim_type=claim_type, reason="quote not in transcript")
            continue
        speaker = str(item.get("speaker") or "unknown").strip()
        subject = item.get("subject")
        spoken = item.get("spoken_value")
        out.append(
            Claim(
                claim_type=claim_type,
                speaker=speaker if speaker in SPEAKERS else "unknown",
                quote=quote[:300],
                subject=str(subject).strip().upper() if subject else None,
                spoken_value=str(spoken).strip() if spoken not in (None, "") else None,
                quote_start=at,
            )
        )
    return out


def extract(
    transcript: str, *, chat: llm.ChatModel | None, mode: llm.CacheMode, model: str
) -> tuple[list[Claim], str]:
    """The claims in one transcript, and the model that found them. Raises MissingApiKey or CacheMiss."""
    template, _ = llm.prompt(PROMPT)
    user = template.replace("{{transcript}}", transcript[:MAX_TRANSCRIPT_CHARS])
    reply, _ = llm.complete(chat, model=model, prompt_version=PROMPT, system=SYSTEM, user=user, mode=mode)
    claims = parse(reply.text, transcript)
    log.info("conversation_claims_extracted", found=len(claims), cache_hit=reply.cache_hit)
    return claims, reply.model


def as_dicts(claims: list[Claim]) -> list[dict[str, Any]]:
    return [
        {
            "claim_type": c.claim_type, "speaker": c.speaker, "quote": c.quote,
            "subject": c.subject, "spoken_value": c.spoken_value,
        }
        for c in claims
    ]  # fmt: skip


__all__ = ["MAX_TRANSCRIPT_CHARS", "PROMPT", "as_dicts", "extract", "parse"]
