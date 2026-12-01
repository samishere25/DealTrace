from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from app.audit.models import AuditLog
from app.audit.service import AuditEntry, _row, verify_rows
from app.core import clock
from app.events.canonical import canonical_hash, canonicalize
from app.events.models import GENESIS_HASH


def test_canonical_json_sorts_keys_and_normalises_values() -> None:
    value = {
        "b": Decimal("566.40"),
        "a": UUID("0193A000-0000-7000-8000-00000000000A"),
        "c": datetime(2026, 10, 20, 17, 5, tzinfo=UTC),
        "d": [1, None, True],
    }
    assert canonicalize(value) == (
        b'{"a":"0193a000-0000-7000-8000-00000000000a","b":"566.40",'
        b'"c":"2026-10-20T17:05:00.000000Z","d":[1,null,true]}'
    )


def test_floats_never_reach_a_hash() -> None:
    with pytest.raises(TypeError, match="floats"):
        canonical_hash({"apr": 7.9})


def test_hash_is_stable_and_order_independent() -> None:
    assert canonical_hash({"x": "1", "y": "2"}) == canonical_hash({"y": "2", "x": "1"})
    assert len(canonical_hash({})) == 64


def _chain(n: int) -> list[AuditLog]:
    rows: list[AuditLog] = []
    prev = GENESIS_HASH
    frozen = clock.FrozenClock(datetime(2026, 12, 1, tzinfo=UTC))
    with clock.use_clock(frozen):
        for i in range(n):
            frozen.advance(timedelta(seconds=1))
            row = _row(
                AuditEntry(action="USER_LOGIN", actor_type="user", actor_id=f"u{i}", after={"n": i}), prev
            )
            rows.append(row)
            prev = row.hash
    return rows


def test_audit_chain_verifies() -> None:
    rows = _chain(4)
    result = verify_rows(rows)
    assert result.valid and result.checked == 4 and result.head_hash == rows[-1].hash


def test_audit_chain_detects_edits_and_gaps() -> None:
    rows = _chain(4)
    rows[2].after = {"n": 99}
    bad = verify_rows(rows)
    assert not bad.valid and bad.first_bad == rows[2].id and "content" in (bad.reason or "")
    rows = _chain(4)
    del rows[1]
    gap = verify_rows(rows)
    assert not gap.valid and gap.first_bad == rows[1].id and "link" in (gap.reason or "")
