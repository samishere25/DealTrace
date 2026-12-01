from typing import Any

import pytest

from app.auth.ratelimit import ACCOUNT_LOCKED, TOO_MANY_ATTEMPTS, LoginGuard
from app.core.config import Settings
from app.core.errors import RateLimited


class FakeRedis:
    """Enough of Redis for the guard; expiry is not simulated."""

    def __init__(self) -> None:
        self.data: dict[str, int | str] = {}

    async def incr(self, name: str) -> int:
        self.data[name] = int(self.data.get(name, 0)) + 1
        return int(self.data[name])

    async def expire(self, name: str, time: int) -> bool:
        return name in self.data

    async def exists(self, *names: str) -> int:
        return sum(1 for n in names if n in self.data)

    async def set(self, name: str, value: str, ex: int | None = None) -> bool:
        self.data[name] = value
        return True

    async def delete(self, *names: str) -> int:
        return sum(1 for n in names if self.data.pop(n, None) is not None)


def _guard(redis: Any) -> LoginGuard:
    return LoginGuard(redis, Settings(_env_file=None))  # type: ignore[call-arg]


async def test_five_attempts_per_minute_per_ip() -> None:
    guard = _guard(FakeRedis())
    for _ in range(5):
        await guard.check_ip("10.0.0.1")
    with pytest.raises(RateLimited, match=TOO_MANY_ATTEMPTS):
        await guard.check_ip("10.0.0.1")
    await guard.check_ip("10.0.0.2")  # other IPs are unaffected


async def test_account_locks_after_ten_failures_and_success_resets() -> None:
    redis = FakeRedis()
    guard = _guard(redis)
    for _ in range(9):
        assert await guard.record_failure("Priya@Example.test") is False
    await guard.record_success("priya@example.test")  # resets the counter (case-insensitive)
    for _ in range(9):
        assert await guard.record_failure("priya@example.test") is False
    await guard.check_not_locked("priya@example.test")
    assert await guard.record_failure("priya@example.test") is True
    with pytest.raises(RateLimited, match=ACCOUNT_LOCKED):
        await guard.check_not_locked("PRIYA@example.test")


async def test_emails_never_stored_in_redis() -> None:
    redis = FakeRedis()
    await _guard(redis).record_failure("priya@example.test")
    assert not any("priya" in k for k in redis.data)
