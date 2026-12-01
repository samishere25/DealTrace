from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core import clock
from app.core.security import (
    InvalidToken,
    create_access_token,
    decode_access_token,
    hash_password,
    sha256_token,
    verify_password,
)

SECRET = "test-secret-with-enough-length-0123456789"


def test_argon2id_hash_and_verify() -> None:
    h = hash_password("correct horse battery staple")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "correct horse battery staple")
    assert not verify_password(h, "wrong")
    assert not verify_password(None, "anything")  # unknown user: still runs a hash, still false
    assert not verify_password("not-a-hash", "x")


def test_access_token_round_trip() -> None:
    uid, gid = uuid4(), uuid4()
    token, expires = create_access_token(
        user_id=uid, dealer_group_id=gid, roles=["auditor", "compliance_officer", "auditor"], secret=SECRET,
        ttl=timedelta(minutes=15),
    )  # fmt: skip
    claims = decode_access_token(token, secret=SECRET)
    assert claims.user_id == uid
    assert claims.dealer_group_id == gid
    assert claims.roles == ("auditor", "compliance_officer")
    assert abs((claims.expires_at - expires).total_seconds()) < 1


def test_expired_or_foreign_tokens_are_rejected() -> None:
    with clock.use_clock(clock.FrozenClock(datetime(2026, 1, 1, tzinfo=UTC))):
        old, _ = create_access_token(
            user_id=uuid4(), dealer_group_id=None, roles=[], secret=SECRET, ttl=timedelta(minutes=15)
        )
    with pytest.raises(InvalidToken):
        decode_access_token(old, secret=SECRET)
    fresh, _ = create_access_token(
        user_id=uuid4(), dealer_group_id=None, roles=[], secret=SECRET, ttl=timedelta(minutes=5)
    )
    with pytest.raises(InvalidToken):
        decode_access_token(fresh, secret="another-secret-of-sufficient-length-xx")
    with pytest.raises(InvalidToken):
        decode_access_token("not.a.jwt", secret=SECRET)


def test_token_hash_is_hex_sha256() -> None:
    h = sha256_token("raw-refresh-token")
    assert len(h) == 64 and h == h.lower()
    assert h != sha256_token("raw-refresh-token-2")
