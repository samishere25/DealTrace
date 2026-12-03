"""`dealtrace llm check`: is Groq ready for the demo? Never prints a key.

For each configured key it asks Groq for the configured model (GET /models/{model}, no tokens used), so a wrong key
(401), a missing model (404) or a limit (429) shows per key. With --chat it also sends one tiny JSON request through
the same client the drafting uses (with key failover), which costs about a hundred tokens. It also reports the cache
mode and how many answers the cache holds.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from app.core.config import Settings
from app.regwatch import llm


@dataclass
class CheckReport:
    lines: list[str] = field(default_factory=list)
    ok: bool = True


def cache_counts() -> tuple[int, int]:
    """(assistant answers, drafting answers) in the cache folder."""
    files = list(llm.CACHE_DIR.glob("*.json")) if llm.CACHE_DIR.exists() else []
    assistant = sum(1 for f in files if f.name.startswith("assistant-"))
    return assistant, len(files) - assistant


def _key_status(key: str, model: str) -> tuple[bool, str]:
    import groq

    try:
        # The list, not GET /models/{id}: ids such as openai/gpt-oss-120b contain a slash, which that path cannot carry.
        ids = {m.id for m in groq.Groq(api_key=key, max_retries=0, timeout=20).models.list().data}
    except groq.APIStatusError as exc:
        reason = {401: "the key is not valid", 403: "the key may not list models",
                  429: "rate limited right now"}.get(exc.status_code, "Groq refused")  # fmt: skip
        return False, f"{exc.status_code} {reason}"
    except groq.APIConnectionError:
        return False, "no connection to Groq"
    if model not in ids:
        return False, f"the key works, but {model} is not among its {len(ids)} models"
    return True, f"ok ({model} available)"


def check(settings: Settings, *, chat: bool = False) -> CheckReport:
    out = CheckReport()
    keys = llm.groq_keys(settings)
    assistant, drafting = cache_counts()
    out.lines.append(f"model: {settings.groq_chat_model}")
    out.lines.append(f"LLM_CACHE_MODE: {settings.llm_cache_mode}; cache: {assistant} assistant answers, "
                     f"{drafting} drafting answers")  # fmt: skip
    opened = bool(settings.openstates_api_key and settings.openstates_api_key.get_secret_value())
    out.lines.append(f"OPENSTATES_API_KEY: {'set' if opened else 'not set'}")
    if not keys:
        out.lines.append("GROQ_API_KEY is not set: add it to backend/.env yourself (never paste it in chat).")
        out.ok = False
        return out
    out.lines.append(f"Groq keys set: {len(keys)}")
    usable = 0
    for i, key in enumerate(keys, start=1):
        good, text = _key_status(key, settings.groq_chat_model)
        usable += good
        out.lines.append(f"  key {i}: {text}")
    if not usable:
        out.ok = False
        return out
    if chat:
        client = llm.GroqChat(settings.groq_chat_model, keys)
        try:
            reply = client.complete("Answer with a JSON object only.", 'Return {"ok": true}.')
            answered = json.loads(reply.text).get("ok") is True
        except Exception as exc:  # report the failure, never a substitute answer
            out.lines.append(f"chat: failed ({type(exc).__name__}: {str(exc)[:160]})")
            out.ok = False
            return out
        tokens = (reply.input_tokens or 0) + (reply.output_tokens or 0)
        out.lines.append(f"chat: {'ok' if answered else 'unexpected answer'} in {reply.latency_ms} ms, {tokens} tokens, "
                         f"key {llm.key_ring(keys).active + 1}")  # fmt: skip
        out.ok = answered
    return out
