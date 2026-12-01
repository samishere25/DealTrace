"""Login protection with Redis (spec 13.5): 5 attempts per minute per IP, and a 15-minute account lock
after 10 failed attempts. Counters are keyed by a hash of the email, so emails never sit in Redis."""

from __future__ import annotations

import hashlib

from redis.asyncio import Redis

from app.core import clock
from app.core.config import Settings
from app.core.errors import RateLimited

TOO_MANY_ATTEMPTS = "Too many sign-in attempts. Wait a minute and try again."
ACCOUNT_LOCKED = "This account is locked after repeated failed sign-ins. Try again in 15 minutes."


def _email_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]


class LoginGuard:
    def __init__(self, redis: Redis, settings: Settings) -> None:
        self.redis = redis
        self.per_minute = settings.login_rate_limit_per_minute
        self.max_failures = settings.login_lockout_failures
        self.lock_seconds = settings.login_lockout_minutes * 60

    async def check_ip(self, ip: str) -> None:
        minute = int(clock.now().timestamp() // 60)
        key = f"login:ip:{ip}:{minute}"
        count = int(await self.redis.incr(key))
        if count == 1:
            await self.redis.expire(key, 60)
        if count > self.per_minute:
            raise RateLimited(TOO_MANY_ATTEMPTS)

    async def check_not_locked(self, email: str) -> None:
        if await self.redis.exists(f"login:lock:{_email_key(email)}"):
            raise RateLimited(ACCOUNT_LOCKED)

    async def record_failure(self, email: str) -> bool:
        """Returns True when this failure locked the account."""
        ek = _email_key(email)
        failures = int(await self.redis.incr(f"login:fail:{ek}"))
        if failures == 1:
            await self.redis.expire(f"login:fail:{ek}", self.lock_seconds)
        if failures >= self.max_failures:
            await self.redis.set(f"login:lock:{ek}", "1", ex=self.lock_seconds)
            await self.redis.delete(f"login:fail:{ek}")
            return True
        return False

    async def record_success(self, email: str) -> None:
        await self.redis.delete(f"login:fail:{_email_key(email)}")
