"""Auth request and response shapes. UserOut matches frontend/src/types `User` (plus `roles`)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ROLE_LABELS: dict[str, str] = {
    "admin": "Administrator",
    "compliance_officer": "Compliance Officer",
    "legal_reviewer": "Legal Reviewer",
    "auditor": "Internal Auditor",
    "fi_manager": "F&I Manager",
}
# The role shown as a user's title when they hold several.
ROLE_PRECEDENCE = ("admin", "compliance_officer", "legal_reviewer", "auditor", "fi_manager")


class UserOut(BaseModel):
    id: str
    name: str
    role: str = Field(description="Display title of the user's main role, e.g. 'Compliance Officer'")
    email: str
    initials: str
    roles: list[str] = Field(description="Role codes the user holds")


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class DemoLoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class DemoAccountOut(BaseModel):
    """A seeded demo sign-in shown on the login page for one-click sign-in."""

    email: str
    name: str
    role: str = Field(description="Role label, e.g. Compliance Officer")
    rooftop: str | None = Field(default=None, description="Set for a user limited to one rooftop")
    initials: str


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105  (OAuth token type, not a secret)
    expires_in: int = Field(description="Seconds until the access token expires")
    expires_at: datetime
    user: UserOut


def initials_of(name: str) -> str:
    parts = [p for p in name.replace("-", " ").split() if p and p[0].isalpha()]
    if not parts:
        return "?"
    letters = parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")
    return letters.upper()


def main_role(roles: set[str]) -> str:
    for role in ROLE_PRECEDENCE:
        if role in roles:
            return ROLE_LABELS[role]
    return "No role"
