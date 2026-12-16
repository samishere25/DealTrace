"""The five seeded demo sign-ins, and the one-click demo sign-in that uses them.

Each demo sign-in is named after its role, so the address says what the person may do. One-click sign-in works only
for these addresses and only while DEMO_QUICK_LOGIN is true; turn it off on any deployment that others can reach.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DemoUser:
    email: str
    name: str
    role: str
    rooftop: str | None  # an F&I manager works for one rooftop; everyone else is group-wide


DEMO_USERS: tuple[DemoUser, ...] = (
    DemoUser("compliance@harborline.example", "Priya Shah", "compliance_officer", None),
    DemoUser("fimanager@harborline.example", "Jordan Lee", "fi_manager", "Harborline Motors San Jose"),
    DemoUser("auditor@harborline.example", "Marcus Reed", "auditor", None),
    DemoUser("legal@harborline.example", "Dana Brooks", "legal_reviewer", None),
    DemoUser("admin@harborline.example", "Alex Morgan", "admin", None),
)


def demo_user(email: str) -> DemoUser | None:
    wanted = email.strip().lower()
    return next((u for u in DEMO_USERS if u.email == wanted), None)
