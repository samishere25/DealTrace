"""Audio to text with Groq Whisper, behind the same key failover the chat model uses.

The audio is held in memory, sent once and dropped: nothing is written to disk or to object storage. Transcripts
are cached by the audio's SHA-256 so re-running a demo, or asking the same file twice, costs one call.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import structlog

from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.regwatch import llm

log = structlog.get_logger(__name__)

CACHE_DIR = llm.CACHE_DIR / "audio"
# Groq's upload limit for the free tier; a longer meeting is split by the caller before it gets here.
MAX_BYTES = 24 * 1024 * 1024
SUFFIXES = (".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".wav", ".webm", ".ogg", ".flac")


@dataclass(frozen=True)
class Transcript:
    text: str
    model: str
    language: str | None
    duration_s: float | None
    audio_sha256: str
    cache_hit: bool = False
    segments: list[dict[str, object]] | None = (
        None  # Whisper's {start, end, text}; None for old cached transcripts
    )


def _as_float(value: object) -> float | None:
    return float(value) if isinstance(value, int | float | str) else None


def _segments(raw: object) -> list[dict[str, object]] | None:
    """Whisper's timed segments as plain {start, end, text} (the SDK gives dicts or objects)."""
    if not isinstance(raw, list) or not raw:
        return None
    out: list[dict[str, object]] = []
    for seg in raw:
        get = seg.get if isinstance(seg, dict) else (lambda k, s=seg: getattr(s, k, None))
        start = _as_float(get("start"))
        if start is not None:
            out.append({"start": start, "end": _as_float(get("end")), "text": str(get("text") or "")})
    return out or None


def audio_sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _cached(sha: str) -> dict[str, object] | None:
    path = CACHE_DIR / f"{sha}.json"
    if not path.exists():
        return None
    loaded: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def _store(sha: str, payload: dict[str, object]) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (CACHE_DIR / f"{sha}.json").write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")


def check_upload(filename: str, data: bytes) -> None:
    if not data:
        raise ValidationFailed("The audio file is empty.")
    if len(data) > MAX_BYTES:
        raise ValidationFailed(
            f"The audio file is {len(data) / 1_048_576:.1f} MB. The limit is {MAX_BYTES // 1_048_576} MB; "
            "split the recording or upload the transcript instead."
        )
    if Path(filename).suffix.lower() not in SUFFIXES:
        raise ValidationFailed(
            f"{Path(filename).suffix or 'That file type'} is not audio. Use one of: {', '.join(SUFFIXES)}."
        )


def transcribe(filename: str, data: bytes, *, mode: llm.CacheMode | None = None) -> Transcript:
    """The spoken words, from the cache when the same audio has been heard before."""
    settings = get_settings()
    cache_mode = mode or settings.llm_cache_mode
    sha = audio_sha(data)
    hit = _cached(sha) if cache_mode in ("read", "readwrite") else None
    if hit is not None:
        return Transcript(
            text=str(hit.get("text", "")), model=str(hit.get("model", "")),
            language=str(hit["language"]) if hit.get("language") else None,
            duration_s=_as_float(hit.get("duration_s")),
            audio_sha256=sha, cache_hit=True, segments=_segments(hit.get("segments")),
        )  # fmt: skip
    if cache_mode == "read":
        raise llm.CacheMiss(
            f"No cached transcript for this audio ({sha[:12]}) and LLM_CACHE_MODE is read (no network calls). "
            "Paste the transcript instead, or set LLM_CACHE_MODE=readwrite."
        )

    keys = llm.groq_keys(settings)
    if not keys:
        raise llm.MissingApiKey(
            "GROQ_API_KEY is not set, so audio cannot be transcribed. Add it to backend/.env yourself, or paste "
            "the transcript instead."
        )
    from groq import Groq  # imported here so the module loads without the SDK in unit tests

    model = settings.groq_transcribe_model
    ring = llm.key_ring(keys)

    def call(i: int) -> object:
        client = Groq(api_key=keys[i])
        return client.audio.transcriptions.create(
            file=(filename, data), model=model, response_format="verbose_json"
        )

    raw = llm.with_failover(ring, call)
    text = str(getattr(raw, "text", "") or "").strip()
    if not text:
        raise ValidationFailed(
            "The audio produced no words. Check the recording, or paste the transcript instead."
        )
    language = getattr(raw, "language", None)
    duration = getattr(raw, "duration", None)
    segments = _segments(getattr(raw, "segments", None))
    payload: dict[str, object] = {
        "text": text, "model": model,
        "language": str(language) if language else None,
        "duration_s": float(duration) if duration is not None else None,
        "segments": segments,
    }  # fmt: skip
    if cache_mode == "readwrite":
        _store(sha, payload)
    log.info("conversation_transcribed", sha=sha[:12], model=model, chars=len(text))
    return Transcript(
        text=text, model=model,
        language=str(language) if language else None,
        duration_s=float(duration) if duration is not None else None,
        audio_sha256=sha, segments=segments,
    )  # fmt: skip


__all__ = ["MAX_BYTES", "SUFFIXES", "Transcript", "audio_sha", "check_upload", "transcribe"]
