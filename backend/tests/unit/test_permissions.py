"""Spec 13.3 role matrix, row by row. 'own' = F&I manager for their own dealers only."""

from uuid import UUID, uuid4

import pytest

from app.auth.deps import CurrentUser
from app.auth.permissions import Action

ROLES = ("admin", "compliance_officer", "legal_reviewer", "auditor", "fi_manager")
Y, N, OWN = "yes", "no", "own"

MATRIX: dict[Action, tuple[str, str, str, str, str]] = {
    #                                admin compl legal audit  fi
    Action.READ:                    (Y,    Y,    Y,    Y,    OWN),
    Action.USE_ASSISTANT:           (Y,    Y,    Y,    Y,    OWN),
    Action.ADD_FINDING_NOTES:       (N,    Y,    N,    N,    OWN),
    Action.DECIDE_FINDING:          (N,    Y,    N,    N,    N),
    Action.EDIT_DRAFT_RULES:        (N,    Y,    Y,    N,    N),
    Action.REVIEW_RULE_VERSIONS:    (N,    Y,    Y,    N,    N),
    Action.ACCEPT_SUGGESTIONS:      (N,    Y,    Y,    N,    N),
    Action.CHANGE_LEGAL_STATUS:     (N,    N,    Y,    N,    N),
    Action.ADD_LEGAL_NOTE:          (N,    N,    Y,    N,    N),
    Action.PAUSE_RULE:              (N,    Y,    N,    N,    N),
    Action.READ_AUDIT:              (Y,    Y,    N,    Y,    N),
    Action.ADMINISTER:              (Y,    N,    N,    N,    N),
}  # fmt: skip

MY_DEALER, OTHER_DEALER = uuid4(), uuid4()


def _user(role: str) -> CurrentUser:
    dealer: UUID | None = MY_DEALER if role == "fi_manager" else None
    return CurrentUser(uuid4(), uuid4(), "x@example.test", "Test Person", ((role, dealer),))


def test_matrix_covers_every_action() -> None:
    assert set(MATRIX) == set(Action)


@pytest.mark.parametrize("action", list(Action))
@pytest.mark.parametrize("role_index", range(5))
def test_role_matrix(action: Action, role_index: int) -> None:
    expected = MATRIX[action][role_index]
    user = _user(ROLES[role_index])
    if expected == Y:
        assert user.can(action, OTHER_DEALER) and user.dealer_scope(action) is None
    elif expected == OWN:
        assert user.can(action, MY_DEALER)
        assert not user.can(action, OTHER_DEALER)
        assert user.dealer_scope(action) == frozenset({MY_DEALER})
    else:
        assert not user.can(action) and not user.can(action, MY_DEALER)


def test_group_role_beats_dealer_scope() -> None:
    both = CurrentUser(
        uuid4(), uuid4(), "x@example.test", "Two Hats", (("fi_manager", MY_DEALER), ("auditor", None))
    )
    assert both.dealer_scope(Action.READ) is None
    assert both.dealer_scope(Action.ADD_FINDING_NOTES) == frozenset({MY_DEALER})
    assert both.roles == {"fi_manager", "auditor"}


def test_no_roles_means_no_access() -> None:
    nobody = CurrentUser(uuid4(), uuid4(), "x@example.test", "No Role", ())
    assert all(not nobody.can(a) for a in Action)
