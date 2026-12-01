"""Administrative user management for the CLI. Runs as dealtrace_owner, which can see every dealer group;
every grant is written to the audit log."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.auth.models import ROLES, User, UserRole
from app.core.db import new_id
from app.core.security import hash_password
from app.tenancy.models import Dealer, DealerGroup


class UserAdminError(ValueError):
    pass


@dataclass(frozen=True)
class CreatedUser:
    user_id: UUID
    created: bool
    role: str
    dealer_id: UUID | None


def create_or_grant(
    session: Session,
    *,
    email: str,
    display_name: str | None,
    password: str | None,
    role: str,
    dealer_name: str | None,
    group_name: str | None,
) -> CreatedUser:
    if role not in ROLES:
        raise UserAdminError(f"Unknown role {role!r}. Use one of: {', '.join(ROLES)}.")
    if role == "fi_manager" and not dealer_name:
        raise UserAdminError("An F&I manager must be given a dealer (--dealer).")

    dealer: Dealer | None = None
    if dealer_name:
        dealer = session.execute(select(Dealer).where(Dealer.name == dealer_name)).scalar_one_or_none()
        if dealer is None:
            raise UserAdminError(f"No dealer named {dealer_name!r}.")
        group_id: UUID | None = dealer.dealer_group_id
    elif group_name:
        group = session.execute(
            select(DealerGroup).where(DealerGroup.name == group_name)
        ).scalar_one_or_none()
        if group is None:
            raise UserAdminError(f"No dealer group named {group_name!r}.")
        group_id = group.id
    else:
        group_id = None  # platform admin

    user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    created = user is None
    if user is None:
        if not password or not display_name:
            raise UserAdminError("A new user needs a name and a password.")
        user = User(
            id=new_id(), dealer_group_id=group_id, email=email, password_hash=hash_password(password),
            display_name=display_name,
        )  # fmt: skip
        session.add(user)
        session.flush()
    elif user.dealer_group_id != group_id:
        raise UserAdminError("That user belongs to a different dealer group.")

    exists = session.execute(
        select(UserRole).where(
            UserRole.user_id == user.id,
            UserRole.role == role,
            UserRole.dealer_id.is_(None) if dealer is None else UserRole.dealer_id == dealer.id,
        )
    ).scalar_one_or_none()
    if exists is None:
        session.add(
            UserRole(id=new_id(), user_id=user.id, role=role, dealer_id=dealer.id if dealer else None)
        )
        session.flush()
        audit.append_sync(
            session,
            audit.AuditEntry(
                action="ROLE_GRANTED", actor_type="system", actor_id="cli", dealer_group_id=group_id,
                entity_type="user", entity_id=user.id,
                after={"role": role, "dealer_id": str(dealer.id) if dealer else None},
            ),
        )  # fmt: skip
    return CreatedUser(user.id, created, role, dealer.id if dealer else None)
