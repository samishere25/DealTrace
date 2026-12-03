"""Chat model access for drafting (spec 11.3, 14.4): Groq through langchain-groq at temperature 0 with JSON
output, behind a small interface so tests use a stub, and an answer cache keyed by input_sha256.

LLM_CACHE_MODE: off (always call), read (answers only from the cache; a miss is an error, no network), readwrite (use
the cache, call on a miss and store the answer). The cache is files in data/llm_cache/<input_sha256>.json, so a
rehearsal run with readwrite lets demo day run offline with read.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from app.core.errors import AppError, ValidationFailed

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


# Groq's free tier refuses a request whose prompt plus answer budget passes 8,000 tokens.
REQUEST_TOKEN_CAP = 8000


def answer_budget(system: str, user: str, cap: int = REQUEST_TOKEN_CAP) -> int:
    """Tokens left for the answer: the cap minus a generous estimate of the prompt (3 characters a token; JSON and law
    text run near 3.7), between 512 and 4,096. A rule card needs about 1,000; test deals need up to about 4,000."""
    prompt_tokens = (len(system) + len(user)) // 3 + 50
    return max(512, min(4096, cap - 200 - prompt_tokens))


class GroqChat:
    """ChatGroq(model, temperature=0) asked for a JSON object, with an answer budget that keeps each request under
    the per-request token cap."""

    def __init__(self, model: str, api_key: str, timeout_s: int = 60) -> None:
        from langchain_groq import ChatGroq
        from pydantic import SecretStr

        self.model = model
        self._llm = ChatGroq(
            model_name=model, api_key=SecretStr(api_key), temperature=0, timeout=timeout_s, max_retries=5
        ).bind(response_format={"type": "json_object"})

    def complete(self, system: str, user: str) -> Reply:
        t0 = time.monotonic()
        llm = self._llm.bind(max_tokens=answer_budget(system, user))
        msg = llm.invoke([("system", system), ("human", user)])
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
    key = s.groq_api_key.get_secret_value() if s.groq_api_key else ""
    return GroqChat(s.groq_chat_model, key) if key else None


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
