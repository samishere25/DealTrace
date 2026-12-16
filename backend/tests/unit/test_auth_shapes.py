from fastapi.testclient import TestClient

from app.auth.schemas import initials_of, main_role
from app.main import create_app


def test_initials_and_title() -> None:
    assert initials_of("Priya Shah") == "PS"
    assert initials_of("Marcus  Reed") == "MR"
    assert initials_of("Cher") == "C"
    assert initials_of("") == "?"
    assert main_role({"fi_manager", "compliance_officer"}) == "Compliance Officer"
    assert main_role({"auditor"}) == "Internal Auditor"
    assert main_role(set()) == "No role"


def test_protected_routes_need_a_token() -> None:
    with TestClient(create_app()) as client:
        for path in ("/api/v1/me", "/api/v1/dealers"):
            r = client.get(path)
            assert r.status_code == 401
            assert r.json()["error"]["code"] == "unauthorized"
        r = client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-token"})
        assert r.status_code == 401


def test_auth_routes_are_in_openapi() -> None:
    with TestClient(create_app()) as client:
        paths = client.get("/openapi.json").json()["paths"]
    for p in (
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/auth/demo-accounts",
        "/api/v1/auth/demo-login",
        "/api/v1/auth/logout",
        "/api/v1/me",
        "/api/v1/dealers",
    ):
        assert p in paths


def test_demo_users_are_the_five_role_addresses() -> None:
    from app.auth.demo import DEMO_USERS, demo_user

    roles = ["compliance_officer", "fi_manager", "auditor", "legal_reviewer", "admin"]
    assert [u.role for u in DEMO_USERS] == roles
    assert demo_user(" Compliance@Harborline.example ") == DEMO_USERS[0]
    assert demo_user("someone@harborline.example") is None
    assert [u.rooftop for u in DEMO_USERS if u.rooftop] == ["Harborline Motors San Jose"]
