"""Several Groq keys: a key that hits its rate limit rests for Groq's retry-after and the request moves on."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.core.config import Settings
from app.regwatch import llm


class Limited(Exception):
    status_code = 429


def _settings(**env: str) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[call-arg]


def test_groq_keys_in_order_without_blanks_or_repeats() -> None:
    s = _settings(GROQ_API_KEY="k1", GROQ_API_KEY_2="k2", GROQ_API_KEY_3="k1")
    assert llm.groq_keys(s) == ["k1", "k2"]
    assert llm.groq_keys(_settings(GROQ_API_KEY_2="only-second")) == ["only-second"]
    assert llm.groq_keys(_settings()) == []


def test_retry_after_is_read_from_groqs_message() -> None:
    assert llm.retry_after_seconds("Please try again in 7m12.432s. Need more tokens?") == pytest.approx(
        432.432
    )
    assert llm.retry_after_seconds("Please try again in 1.26s.") == pytest.approx(1.26)
    assert llm.retry_after_seconds("Please try again in 1h2m") == 3720
    assert llm.retry_after_seconds("no hint") == 60


def test_only_429_moves_to_the_next_key() -> None:
    assert llm.is_rate_limited(Limited("Error code: 429 - rate_limit_exceeded"))
    assert not llm.is_rate_limited(Exception("Error code: 413 - Request too large ... rate_limit_exceeded"))


def test_a_limited_key_rests_and_the_next_one_answers() -> None:
    ring = llm.KeyRing(2)
    calls: list[int] = []

    def call(i: int) -> str:
        calls.append(i)
        if i == 0:
            raise Limited("Error code: 429 - Please try again in 7m12s.")
        return f"answer from key {i + 1}"

    assert llm.with_failover(ring, call) == "answer from key 2" and calls == [0, 1] and ring.active == 1
    assert ring.order() == [1, 0]  # the first key rests, so the second is tried first now
    calls.clear()
    assert llm.with_failover(ring, call) == "answer from key 2" and calls == [1]


def test_all_keys_limited_raises_the_last_limit_and_other_errors_pass_through() -> None:
    ring = llm.KeyRing(2)

    def limited(i: int) -> str:
        raise Limited(f"Error code: 429 - key {i}")

    with pytest.raises(Limited, match="key 1"):
        llm.with_failover(ring, limited)

    def broken(i: int) -> str:
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        llm.with_failover(llm.KeyRing(2), broken)


def test_async_failover() -> None:
    ring = llm.KeyRing(3)

    async def call(i: int) -> int:
        if i < 2:
            raise Limited("Error code: 429")
        return i

    assert asyncio.run(llm.with_failover_async(ring, call)) == 2 and ring.active == 2


def test_groq_chat_moves_to_the_second_key(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = llm.GroqChat("openai/gpt-oss-120b", ["key-one-not-real", "key-two-not-real"])

    class Fake:
        def __init__(self, fail: bool) -> None:
            self.fail = fail

        def bind(self, **kwargs: Any) -> Fake:
            return self

        def invoke(self, messages: Any) -> Any:
            if self.fail:
                raise Limited("Error code: 429 - Please try again in 30s.")
            return type(
                "Msg", (), {"text": '{"ok": true}', "content": '{"ok": true}', "usage_metadata": {}}
            )()

    chat._llms = [Fake(True), Fake(False)]  # type: ignore[list-item]
    chat._ring = llm.KeyRing(2)
    assert chat.complete("system", "user").text == '{"ok": true}' and chat._ring.active == 1


def test_llm_check_reports_keys_without_printing_them(monkeypatch: pytest.MonkeyPatch) -> None:
    from pydantic import SecretStr

    from app.ops import llm_check

    monkeypatch.setattr(
        llm_check,
        "_key_status",
        lambda key, model: (key.endswith("good"), "ok" if key.endswith("good") else "401"),
    )
    s = Settings.model_construct(groq_api_key=SecretStr("gsk_secret_good"), groq_api_key_2=SecretStr("gsk_secret_bad"),
                                 groq_api_key_3=None, groq_chat_model="openai/gpt-oss-120b", llm_cache_mode="read",
                                 openstates_api_key=None)  # fmt: skip
    report = llm_check.check(s)
    text = "\n".join(report.lines)
    assert report.ok and "Groq keys set: 2" in text and "key 1: ok" in text and "key 2: 401" in text
    assert "gsk_secret" not in text
    none = llm_check.check(Settings.model_construct(groq_api_key=None, groq_api_key_2=None, groq_api_key_3=None,
                                                    groq_chat_model="m", llm_cache_mode="off", openstates_api_key=None))  # fmt: skip
    assert not none.ok and "GROQ_API_KEY is not set" in "\n".join(none.lines)


def test_clients_wait_out_per_minute_limits_with_any_key_count() -> None:
    # A per-minute 429 is waited out inside Groq's client; only a daily limit should move a request to another key.
    for keys in (["key-one-not-real"], ["key-one-not-real", "key-two-not-real"]):
        chat = llm.GroqChat("openai/gpt-oss-120b", keys)
        assert all(c.bound.max_retries == llm.CLIENT_RETRIES for c in chat._llms)  # type: ignore[attr-defined]
    assert llm.CLIENT_RETRIES >= 3
