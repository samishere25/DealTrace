"""The Law Time Machine without a database: which rulebook a date picks, and how a verdict is said to have moved."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.rules.evaluator import select_version
from app.rules.models import RuleVersion
from app.timemachine import service
from app.timemachine.schemas import ReplayIn, ReplayOut, ReplayScope

CARS_ACT = date(2026, 10, 1)


def version(no: int, frm: date, to: date | None = None, status: str = "active") -> RuleVersion:
    return RuleVersion(version_no=no, effective_from=frm, effective_to=to, status=status)


# --- which version is in force on a date ------------------------------------------------------------------------


def test_a_date_picks_the_version_whose_range_contains_it() -> None:
    history = [
        version(1, date(2025, 1, 1), CARS_ACT, status="superseded"),
        version(2, CARS_ACT),
    ]
    assert select_version(history, date(2025, 6, 1)).version_no == 1
    assert select_version(history, CARS_ACT).version_no == 2
    assert select_version(history, date(2027, 1, 1)).version_no == 2


def test_the_day_a_version_ends_already_belongs_to_the_next_one() -> None:
    """effective_from <= on < effective_to: the ranges meet without overlapping."""
    history = [version(1, date(2025, 1, 1), CARS_ACT, status="superseded"), version(2, CARS_ACT)]
    assert select_version(history, CARS_ACT - timedelta(days=1)).version_no == 1
    assert select_version(history, CARS_ACT).version_no == 2


def test_a_date_before_every_version_has_no_rulebook_at_all() -> None:
    assert select_version([version(1, CARS_ACT)], date(2024, 1, 1)) is None


def test_a_scheduled_version_is_what_makes_tomorrow_answerable() -> None:
    """The point of the feature: a version dated ahead is picked for a date on or after its effective_from."""
    future = version(2, date(2027, 1, 1), status="scheduled")
    assert select_version([future], date(2026, 12, 31)) is None
    assert select_version([future], date(2027, 1, 1)).version_no == 2


def test_the_statuses_that_count_as_a_rulebook() -> None:
    # A superseded version still judges the deals of its day, so a past date can still reach it.
    assert "superseded" in service.LIVE
    assert "active" in service.LIVE
    # Dated but not yet in force: only these answer "if it took effect tomorrow".
    assert set(service.PENDING) == {"approved", "scheduled"}
    # A draft nobody approved is never part of any rulebook.
    assert "draft" not in service.LIVE + service.PENDING
    assert "in_review" not in service.LIVE + service.PENDING


# --- how a verdict is said to have moved ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("as_of", "baseline", "expected"),
    [
        (True, False, "newly_failing"),
        (False, True, "no_longer_failing"),
        (True, True, "unchanged_failing"),
        (False, False, "unchanged_clear"),
    ],
)
def test_movement_compares_the_two_rulebooks(as_of: bool, baseline: bool, expected: str) -> None:
    assert service._movement(as_of, baseline) == expected


# --- the slider's stops -----------------------------------------------------------------------------------------


def test_a_stop_names_the_rule_when_there_is_only_one() -> None:
    assert service._stop_label("in_force", ["CA.CARS.GAP"]) == "CA.CARS.GAP in force"
    assert service._stop_label("retired", ["CA.CARS.GAP"]) == "CA.CARS.GAP retired"


def test_a_stop_counts_the_rules_when_several_change_the_same_day() -> None:
    assert service._stop_label("scheduled", ["A", "B", "C"]) == "3 rules scheduled"


# --- the scope ---------------------------------------------------------------------------------------------------


def test_the_sample_is_capped_so_one_drag_of_the_slider_stays_cheap() -> None:
    assert ReplayScope().limit == 400
    with pytest.raises(ValidationError):
        ReplayScope(limit=0)
    with pytest.raises(ValidationError):
        ReplayScope(limit=10_001)


def test_pending_versions_are_counted_unless_the_caller_says_otherwise() -> None:
    assert ReplayIn(as_of=CARS_ACT).include_pending is True
    assert ReplayIn(as_of=CARS_ACT, include_pending=False).include_pending is False


def test_the_baseline_is_always_the_deals_own_date() -> None:
    """The comparison is fixed: a reviewer cannot be shown a delta against some other rulebook by accident."""
    assert ReplayOut.model_fields["baseline"].default == "deal_date"


def test_filters_narrow_by_dealer_and_contract_date() -> None:
    body = ReplayIn(
        as_of=CARS_ACT,
        scope=ReplayScope(
            dealer_id="0193a000-0000-7000-8000-0000000000d1",
            contracted_from=date(2026, 1, 1),
            contracted_to=date(2026, 12, 31),
        ),
    )
    assert len(service._filters(body, None)) == 3
    # A reader limited to some dealers gets that limit on top of their own filters.
    assert len(service._filters(ReplayIn(as_of=CARS_ACT), frozenset())) == 1
    assert service._filters(ReplayIn(as_of=CARS_ACT), None) == []
