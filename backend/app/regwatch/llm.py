"""Chat model access for drafting (spec 11.3, 14.4): Groq through langchain-groq at temperature 0 with JSON
output, behind a small interface so tests use a stub, and an answer cache keyed by input_sha256.

LLM_CACHE_MODE: off (always call), read (answers only from the cache; a miss is an error, no network), readwrite (use
the cache, call on a miss and store the answer). The cache is files in data/llm_cache/<input_sha256>.json, so a
rehearsal run with readwrite lets demo day run offline with read.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, TypeVar

import structlog

from app.core.errors import AppError, ValidationFailed

if TYPE_CHECKING:
    from app.core.config import Settings

log = structlog.get_logger(__name__)
T = TypeVar("T")

CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "llm_cache"
PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
CacheMode = Literal["off", "read", "readwrite"]


class MissingApiKey(ValidationFailed):
    """Raised when a live call is needed and GROQ_API_KEY is empty. The user adds it to backend/.env themselves."""


class CacheMiss(AppError):
    pass


@dataclass(frozen=True)
class Reply:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    cache_hit: bool = False


class ChatModel(Protocol):
    model: str

    def complete(self, system: str, user: str) -> Reply: ...


# --- Groq keys: failover on rate limits -------------------------------------------------------------------

_WAIT = re.compile(r"try again in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", re.IGNORECASE)


def groq_keys(settings: Settings) -> list[str]:
    """The configured Groq keys in order (GROQ_API_KEY, then _2 and _3), without blanks or repeats."""
    out: list[str] = []
    for secret in (settings.groq_api_key, settings.groq_api_key_2, settings.groq_api_key_3):
        key = secret.get_secret_value().strip() if secret else ""
        if key and key not in out:
            out.append(key)
    return out


def retry_after_seconds(message: str, default: float = 60.0) -> float:
    """How long Groq says to wait ("Please try again in 7m12.4s"), else a minute."""
    m = _WAIT.search(message)
    if not m or not any(m.groups()):
        return default
    h, mins, secs = (float(g) if g else 0.0 for g in m.groups())
    return h * 3600 + mins * 60 + secs


def is_rate_limited(exc: BaseException) -> bool:
    """A 429 from Groq (tokens or requests per minute or day). A 413 (request too large) is not: every key has it."""
    return getattr(exc, "status_code", None) == 429 or "Error code: 429" in str(exc)


class KeyRing:
    """Groq keys in order of preference. A key that hits its rate limit rests until Groq's retry-after has passed;
    the others are tried first meanwhile. The state lives in each process (API, worker, CLI)."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.active = 0
        self._until = [0.0] * size
        self._lock = threading.Lock()

    def order(self) -> list[int]:
        now = time.monotonic()
        with self._lock:
            ready = [i for i in range(self.size) if self._until[i] <= now]
            resting = sorted(
                (i for i in range(self.size) if self._until[i] > now), key=lambda i: self._until[i]
            )
        return ready + resting

    def rest(self, i: int, seconds: float) -> None:
        with self._lock:
            self._until[i] = time.monotonic() + seconds

    def used(self, i: int) -> None:
        self.active = i


_RINGS: dict[tuple[str, ...], KeyRing] = {}


def key_ring(keys: list[str]) -> KeyRing:
    """One ring per set of keys, shared by every client in the process."""
    return _RINGS.setdefault(tuple(keys), KeyRing(len(keys)))


def _limited(ring: KeyRing, i: int, exc: BaseException) -> None:
    wait = retry_after_seconds(str(exc))
    ring.rest(i, wait)
    log.warning("groq_key_rate_limited", key_number=i + 1, keys=ring.size, rests_s=round(wait))


def with_failover(ring: KeyRing, call: Callable[[int], T]) -> T:
    """call(i) with key i, moving to the next key when one is rate limited. Other errors are raised at once."""
    last: BaseException | None = None
    for i in ring.order():
        try:
            out = call(i)
        except Exception as exc:
            if not is_rate_limited(exc) or ring.size == 1:
                raise
            _limited(ring, i, exc)
            last = exc
            continue
        ring.used(i)
        return out
    assert last is not None
    raise last


async def with_failover_async(ring: KeyRing, call: Callable[[int], Awaitable[T]]) -> T:
    last: BaseException | None = None
    for i in ring.order():
        try:
            out = await call(i)
        except Exception as exc:
            if not is_rate_limited(exc) or ring.size == 1:
                raise
            _limited(ring, i, exc)
            last = exc
            continue
        ring.used(i)
        return out
    assert last is not None
    raise last


# Groq's free tier allows 8,000 tokens a minute, so one request (prompt plus answer budget) must stay under it.
REQUEST_TOKEN_CAP = 8000

# Retries inside Groq's client, with every key count. A per-minute limit (TPM) answers 429 with a retry-after under a
# minute, which the client waits out, so a long assistant turn finishes on its key; moving to another key would
# restart the turn and hit that key's per-minute limit too. A daily limit has a long retry-after: the client gives up
# after a few short backoffs and with_failover rests the key and moves to the next one.
CLIENT_RETRIES = 5


# Characters per token for the prompt estimate. Measured on the drafting prompt: 21,950 characters were 5,891 tokens
# (3.7). At 3 the estimate left the answer only 512 tokens, which a reasoning model spends before writing any JSON
# (Groq then answers 400 json_validate_failed); 3.5 still keeps a margin under the cap.
CHARS_PER_TOKEN = 3.5
# gpt-oss models reason before they answer; drafting asks for little reasoning so the answer budget goes to the JSON.
REASONING_EFFORT = "low"


def prompt_tokens(system: str, user: str) -> int:
    return int((len(system) + len(user)) / CHARS_PER_TOKEN) + 50


def answer_budget(system: str, user: str, cap: int = REQUEST_TOKEN_CAP) -> int:
    """Tokens left for the answer: the cap minus an estimate of the prompt (CHARS_PER_TOKEN), between 512 and 6,000.
    A rule card needs about 1,000; four test deals need up to about 5,000."""
    return max(512, min(6000, cap - 200 - prompt_tokens(system, user)))


def reasoning_effort(model: str) -> str | None:
    return REASONING_EFFORT if model.startswith("openai/gpt-oss") else None


class GroqChat:
    """ChatGroq(model, temperature=0) asked for a JSON object, with an answer budget that keeps each request under
    the per-request token cap. With several keys, a rate-limited key hands the request to the next one."""

    def __init__(self, model: str, api_key: str | list[str], timeout_s: int = 60) -> None:
        from langchain_groq import ChatGroq
        from pydantic import SecretStr

        keys = [api_key] if isinstance(api_key, str) else api_key
        self.model = model
        self._ring = key_ring(keys)
        self._llms = [
            ChatGroq(
                model_name=model,
                api_key=SecretStr(k),
                temperature=0,
                timeout=timeout_s,
                max_retries=CLIENT_RETRIES,
                reasoning_effort=reasoning_effort(model),
            ).bind(response_format={"type": "json_object"})
            for k in keys
        ]

    def complete(self, system: str, user: str) -> Reply:
        t0 = time.monotonic()
        budget = answer_budget(system, user)
        msg = with_failover(
            self._ring,
            lambda i: self._llms[i].bind(max_tokens=budget).invoke([("system", system), ("human", user)]),
        )
        usage: dict[str, Any] = getattr(msg, "usage_metadata", None) or {}
        text = msg.text if hasattr(msg, "text") and isinstance(msg.text, str) else str(msg.content)
        return Reply(
            text,
            self.model,
            usage.get("input_tokens"),
            usage.get("output_tokens"),
            int((time.monotonic() - t0) * 1000),
        )


def chat_from_settings() -> ChatModel | None:
    from app.core.config import get_settings

    s = get_settings()
    keys = groq_keys(s)
    return GroqChat(s.groq_chat_model, keys) if keys else None


def prompt(name: str) -> tuple[str, str]:
    """(text, sha256) of prompts/<name>.md."""
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    return text, hashlib.sha256(text.encode()).hexdigest()


def input_sha(model: str, prompt_version: str, system: str, user: str) -> str:
    return hashlib.sha256(
        json.dumps([model, prompt_version, system, user], ensure_ascii=False).encode()
    ).hexdigest()


def complete(chat: ChatModel | None, *, model: str, prompt_version: str, system: str, user: str, mode: CacheMode,
             cache_dir: Path = CACHE_DIR) -> tuple[Reply, str]:  # fmt: skip
    """One answer, from the cache or the model, and its input_sha256."""
    sha = input_sha(model, prompt_version, system, user)
    path = cache_dir / f"{sha}.json"
    if mode in ("read", "readwrite") and path.exists():
        cached = json.loads(path.read_text(encoding="utf-8"))
        return Reply(cached["text"], cached.get("model", model), cached.get("input_tokens"), cached.get("output_tokens"),
                     0, cache_hit=True), sha  # fmt: skip
    if mode == "read":
        raise CacheMiss(
            f"No cached answer for input {sha[:12]} and LLM_CACHE_MODE is read (no network calls)."
        )
    if chat is None:
        raise MissingApiKey(
            "GROQ_API_KEY is not set. Add it to backend/.env yourself (never paste it in chat), then run again."
        )
    reply = chat.complete(system, user)
    if mode == "readwrite":
        cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"text": reply.text, "model": reply.model, "input_tokens": reply.input_tokens,
                                    "output_tokens": reply.output_tokens}, ensure_ascii=False) + "\n", encoding="utf-8")  # fmt: skip
    return reply, sha
