"""Phase 10: the assistant's tools run on the dealtrace_assistant role, which can read but never write."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

pytestmark = pytest.mark.integration


def test_assistant_role_cannot_write(engines: Callable[[str], Engine]) -> None:
    with engines("assistant").connect() as c:
        c.execute(text("SELECT count(*) FROM rules")).scalar()
        for sql in ("INSERT INTO notifications (id, dealer_group_id, kind, title) VALUES (gen_random_uuid(), gen_random_uuid(), 'job_done', 'x')",
                    "UPDATE findings SET status = 'dismissed'", "DELETE FROM rule_versions"):  # fmt: skip
            with pytest.raises(ProgrammingError, match="permission denied"):
                c.execute(text(sql))
            c.rollback()
