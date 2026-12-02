"""Phase 7 (2b): every review endpoint the frontend uses is mounted under /api/v1."""

from __future__ import annotations

from app.main import create_app

EXPECTED = {
    ("GET", "/api/v1/findings"), ("GET", "/api/v1/findings/{finding_id}"), ("POST", "/api/v1/findings/{finding_id}/decision"),
    ("GET", "/api/v1/notifications"), ("PATCH", "/api/v1/notifications/{notification_id}"),
    ("POST", "/api/v1/notifications/read-all"), ("GET", "/api/v1/dashboard/summary"), ("GET", "/api/v1/rules"),
    ("PATCH", "/api/v1/rules/{rule_id}"), ("GET", "/api/v1/rules/{rule_id}/blast-radius"),
    ("POST", "/api/v1/sandbox/evaluate"), ("GET", "/api/v1/audit-log"), ("POST", "/api/v1/audit-log/verify"),
    ("POST", "/api/v1/admin/reset"), ("GET", "/api/v1/stream/queue"), ("GET", "/api/v1/rules/{rule_id}/versions"),
    ("GET", "/api/v1/rule-versions/{version_id}"), ("POST", "/api/v1/rule-versions/{version_id}/approve"),
    ("POST", "/api/v1/rule-versions/{version_id}/request-changes"), ("POST", "/api/v1/rule-versions/{version_id}/reject"),
}  # fmt: skip


def test_review_endpoints_are_mounted() -> None:
    app = create_app()
    mounted = {(m.upper(), path) for path, ops in app.openapi()["paths"].items() for m in ops}
    assert mounted >= EXPECTED, sorted(EXPECTED - mounted)
