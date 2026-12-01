from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core import clock


def test_frozen_clock_is_injected_and_restored() -> None:
    at = datetime(2026, 10, 20, 17, 5, tzinfo=UTC)
    with clock.use_clock(clock.FrozenClock(at)) as c:
        assert clock.now() == at
        assert isinstance(c, clock.FrozenClock)
        c.advance(timedelta(minutes=25))
        assert clock.now() == at + timedelta(minutes=25)
    assert clock.now() != at + timedelta(minutes=25)


def test_isoformat_z_has_microseconds_and_z() -> None:
    pacific = timezone(timedelta(hours=-7))
    value = datetime(2026, 10, 20, 10, 5, 0, 12, tzinfo=pacific)
    assert clock.isoformat_z(value) == "2026-10-20T17:05:00.000012Z"


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValueError):
        clock.isoformat_z(datetime(2026, 10, 20))
    with pytest.raises(ValueError):
        clock.FrozenClock(datetime(2026, 10, 20))
