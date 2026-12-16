"""Phase 11 endpoints the frontend reads once its mocks are gone: lenders, one rule, the impact check, deal activity
with hashes, public ids in the audit log, search links and rule versions with the cited law text. Needs Docker."""

from __future__ import annotations

import hashlib
import io
import os
import zipfile
from collections.abc import Callable, Iterator
from datetime import date, datetime
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from app.auth.models import User
from app.core import storage
from app.core.cache import get_redis
from app.core.config import get_settings
from app.core.db import new_id
from app.dms_sim import scenarios
from app.evidence import service as evidence
from app.evidence.models import EvidencePack
from app.regwatch.models import LegalDocument
from app.regwatch.replay import load_seed
from app.rules import versioning
from app.rules.load_gold import load
from app.rules.models import RuleVersion
from tests.integration.conftest import role_url

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]
KEY = "dt_integration_ingest_key_0123456789abcdef"
PW = "integration-demo-password"
UUID_LEN = 36


def _store(key: str, data: bytes, mime: str) -> None:
    return None


@pytest.fixture(scope="module")
def api(migrated: PostgresContainer, engines: Engines) -> Iterator[TestClient]:
    with RedisContainer("redis:7-alpine") as r:
        url = f"redis://{r.get_container_host_ip()}:{r.get_exposed_port(6379)}/0"
        os.environ.update({
            "DATABASE_URL": role_url(migrated, "app"), "DATABASE_URL_OWNER": role_url(migrated, "owner"),
            "DATABASE_URL_SIM": role_url(migrated, "sim"), "JWT_SECRET": "integration-secret-0123456789abcdef0123",
            "REDIS_URL": url, "INGEST_API_KEY": KEY, "DEMO_PASSWORD": PW,
        })  # fmt: skip
        get_settings.cache_clear()
        from app.core import db
        from app.dms_sim.seed import ensure_tenant
        from app.main import create_app

        tenant = ensure_tenant(get_settings())
        app = create_app()
        redis = Redis.from_url(url, decode_responses=True)
        app.dependency_overrides[get_redis] = lambda: redis
        with TestClient(app) as c:
            sc = scenarios.load("dt_10482", dealer_id=tenant.dealer_ids["HM-SJ"])
            events = [{"deal_number": sc.deal_number, "event_type": e.event_type, "payload": e.payload,
                       "occurred_at": e.occurred_at.isoformat(), "actor_id": e.actor_id,
                       "idempotency_key": e.idempotency_key, "source": sc.source} for e in sc.events]  # fmt: skip
            assert (
                c.post(
                    "/api/v1/ingest/events", json={"events": events}, headers={"X-API-Key": KEY}
                ).status_code
                == 200
            )
            # The gold cards and their impact replay (shared database: another module may have loaded them already).
            with Session(engines("owner")) as s, s.begin():
                if (
                    s.execute(select(LegalDocument).where(LegalDocument.external_id == "CIV-1784.42")).first()
                    is None
                ):
                    load_seed(s, store=_store, embedder=None)
                user = User(
                    id=new_id(),
                    email=f"ui.loader.{new_id()}@harborline.example",
                    password_hash="x",
                    display_name="UI Loader",
                )
                s.add(user)
                s.flush()
                load(s, loaded_by=user.id, store=_store, replay_deals=True)
            yield c
        db._async_engines.clear()
        db._sync_engines.clear()
        get_settings.cache_clear()


@pytest.fixture(scope="module")
def priya(api: TestClient) -> dict[str, str]:
    r = api.post("/api/v1/auth/login", json={"email": "compliance@harborline.example", "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_lenders_and_one_rule(api: TestClient, priya: dict[str, str]) -> None:
    lenders = api.get("/api/v1/lenders", headers=priya).json()
    assert {"id": "PCCU", "name": "Pacific Crest Credit Union"} in lenders and len(lenders) == 3
    rule = api.get("/api/v1/rules/DT.POLICY.PAYMENT_MASKING", headers=priya)
    assert rule.status_code == 200, rule.text
    assert rule.json()["lane"] == "policy" and rule.json()["id"] == "DT.POLICY.PAYMENT_MASKING"
    assert api.get("/api/v1/rules/CA.NO.SUCH_RULE", headers=priya).status_code == 404


def test_impact_check_adds_up(api: TestClient, priya: dict[str, str]) -> None:
    path = "/api/v1/rules/DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED/impact-check"
    off = api.post(path, headers=priya, json={"type": "disable"})
    assert off.status_code == 200, off.text
    body: dict[str, Any] = off.json()
    # Replay rows are tenant rows: when another module loaded the cards first, this group may have none yet.
    assert body["basis"] == "replay" and body["scanned_deals"] >= body["affected_deals"] >= 0
    assert body["affected_deals"] == sum(r["deals"] for r in body["by_rooftop"])
    assert body["affected_dealers"] == len(body["by_rooftop"])
    assert (
        round(sum(r["refund_exposure"] for r in body["by_rooftop"]), 2) == body["estimated_refund_exposure"]
    )
    assert len(body["sample_deals"]) <= 6

    later = api.post(
        path, headers=priya, json={"type": "effective_date", "effective_date": "2099-01-01"}
    ).json()
    assert later["affected_deals"] == 0 and later["by_rooftop"] == []
    stricter = api.post(path, headers=priya, json={"type": "threshold", "threshold_pct": 20}).json()
    assert stricter["basis"] == "estimate" and stricter["affected_deals"] >= body["affected_deals"]
    assert api.post(path, headers=priya, json={"type": "effective_date"}).status_code == 422


def test_audit_rows_show_public_ids(api: TestClient, priya: dict[str, str]) -> None:
    key = "DT.POLICY.RATE_CHANGE_NO_REASON"
    assert (
        api.patch(
            f"/api/v1/rules/{key}", headers=priya, json={"enabled": False, "reason": "Integration check"}
        ).status_code
        == 200
    )
    assert (
        api.patch(
            f"/api/v1/rules/{key}", headers=priya, json={"enabled": True, "reason": "Integration check done"}
        ).status_code
        == 200
    )
    rows = api.get("/api/v1/audit-log", headers=priya, params={"entity": "rule"}).json()["items"]
    assert rows and all(len(r["entity_id"]) != UUID_LEN for r in rows)
    assert rows[0]["entity_id"] == key and rows[0]["action"] == "Rule resumed"

    activity = api.get("/api/v1/deals/DT-10482/activity", headers=priya)
    assert activity.status_code == 200
    for a in activity.json():
        assert a["hash"] and a["actor_name"] and len(a["entity_id"]) != UUID_LEN


def test_search_links_to_pages(api: TestClient, priya: dict[str, str]) -> None:
    hits = api.get("/api/v1/search", headers=priya, params={"q": "PAYMENT_MASKING"}).json()
    assert {"kind": "rule", "href": "/rules/DT.POLICY.PAYMENT_MASKING/blast-radius"}.items() <= next(
        h for h in hits if h["kind"] == "rule"
    ).items()
    deals = api.get("/api/v1/search", headers=priya, params={"q": "DT-10482"}).json()
    assert any(h["href"] == "/deals/DT-10482" for h in deals)


def test_rule_version_shows_the_cited_law(api: TestClient, priya: dict[str, str]) -> None:
    versions = api.get("/api/v1/rules/CA.CARS.EV_OIL_CHANGE/versions", headers=priya).json()
    v = api.get(f"/api/v1/rule-versions/{versions[-1]['id']}", headers=priya).json()
    assert v["citations"] and "conflicts" in v
    for c in v["citations"]:
        assert c["document"] and c["section_ref"] and c["section_text"]
        if c["highlight_start"] is not None:
            assert 0 <= c["highlight_start"] <= c["highlight_end"] <= len(c["section_text"])
    assert any(c["verification"] == "verified" and c["highlight_start"] is not None for c in v["citations"])


# --- pre-signing guard, evidence pack, customer QR ---------------------------------------------------------------------


def _audit_actions(engines: Engines, deal_number: str) -> list[str]:
    with Session(engines("owner")) as s:
        rows = s.execute(text("SELECT a.action FROM audit_log a JOIN deals d ON d.id = a.entity_id "
                              "WHERE d.deal_number = :n ORDER BY a.at, a.id"), {"n": deal_number}).scalars().all()  # fmt: skip
    return list(rows)


@pytest.fixture(scope="module")
def active_cards(api: TestClient, engines: Engines) -> None:
    """The gold cards active (approved by someone other than the loader), as on the demo stack."""
    with Session(engines("owner")) as s, s.begin():
        priya_id = s.execute(
            select(User.id).where(User.email == "compliance@harborline.example")
        ).scalar_one()
        # Only versions already in force on the demo date; other modules leave future-dated drafts in review.
        in_force = select(RuleVersion).where(
            RuleVersion.status == "in_review", RuleVersion.effective_from <= date(2026, 12, 2)
        )
        for v in s.execute(in_force).scalars().all():
            versioning.transition(s, v, versioning.Request(to="approved", actor_id=priya_id))
            versioning.transition(s, v, versioning.Request(to="active", today=date(2026, 12, 2)))


def test_precheck_warns_before_terms_and_logs_each_new_result(
    api: TestClient, priya: dict[str, str], engines: Engines, active_cards: None
) -> None:
    before = api.get("/api/v1/deals/DT-10482", headers=priya).json()
    r = api.post("/api/v1/deals/DT-10482/precheck", headers=priya, json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "red" and body["menu"]["term_months"] == 72
    first = next(w for w in body["warnings"] if w["rule_key"] == "CA.CARS.LOWER_PAYMENT_WARNING")
    assert first["level"] == "red" and first["lane"] == "law"
    assert body["warnings"][0]["level"] == "red"  # red sorts first
    assert first["section"] == "§1784.41(d)" and first["quote"] and first["reason"] and first["suggested_fix"]
    assert all(w["level"] == "amber" for w in body["warnings"] if w["lane"] == "policy")
    assert (body["figures"]["monthly_payment"], body["figures"]["total_of_payments"]) == (547.26, 39402.96)
    assert body["logged"] == ["PRECHECK_RUN"]
    # The same menu again: nothing new to log.
    assert (
        api.post("/api/v1/deals/DT-10482/precheck", headers=priya, json={"menu": body["menu"]}).json()[
            "logged"
        ]
        == []
    )
    fixed = {**body["menu"], "disclosures": [*body["menu"]["disclosures"], "lower_payment_warning"]}
    again = api.post("/api/v1/deals/DT-10482/precheck", headers=priya, json={"menu": fixed}).json()
    assert all(w["rule_key"] != "CA.CARS.LOWER_PAYMENT_WARNING" for w in again["warnings"])
    assert again["logged"] == ["PRECHECK_RUN", "PRECHECK_RESOLVED"]
    # A dry run: no finding, no deal event, the deal's numbers unchanged.
    after = api.get("/api/v1/deals/DT-10482", headers=priya).json()
    assert after["open_findings"] == before["open_findings"] and after["versions"] == before["versions"]
    assert len(api.get("/api/v1/deals/DT-10482/events", headers=priya).json()) == 25
    assert "fraud" not in r.text.lower()
    # The dashboard feed says what happened and links the deal.
    feed = api.get("/api/v1/activity", headers=priya, params={"limit": 5}).json()
    shown = {(a["text"], a["href"], a["kind"]) for a in feed[:3]}
    assert ("cleared the pre-sign check on DT-10482", "/deals/DT-10482", "deal") in shown
    assert ("ran the pre-sign check on DT-10482", "/deals/DT-10482", "deal") in shown


def test_accepting_terms_over_red_warnings_needs_a_reason(
    api: TestClient, priya: dict[str, str], engines: Engines, active_cards: None
) -> None:
    menu = api.post("/api/v1/deals/DT-10482/precheck", headers=priya, json={}).json()["menu"]
    path = "/api/v1/deals/DT-10482/precheck/accept"
    refused = api.post(path, headers=priya, json={"menu": menu, "override_reason": "ok"})
    assert refused.status_code == 422 and "override reason" in refused.text
    ok = api.post(
        path,
        headers=priya,
        json={"menu": menu, "override_reason": "Customer chose the 72-month term in writing."},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["overridden"] is True and "CA.CARS.LOWER_PAYMENT_WARNING" in ok.json()["red_rule_keys"]
    assert "PRECHECK_OVERRIDDEN" in _audit_actions(engines, "DT-10482")
    clean = {**menu, "disclosures": [*menu["disclosures"], "lower_payment_warning"]}
    assert api.post(path, headers=priya, json={"menu": clean}).json()["overridden"] is False


class _MemoryStore:
    """Stands in for the object-locked evidence bucket: versions per key, a retention date per version."""

    def __init__(self) -> None:
        self.objects: dict[str, list[tuple[str, bytes, datetime | None]]] = {}

    def put_retained(self, bucket: str, key: str, data: bytes, mime: str, until: datetime) -> str:
        version = f"v{sum(len(v) for v in self.objects.values()) + 1}"
        self.objects.setdefault(key, []).append((version, data, until))
        return version

    def put_version(self, bucket: str, key: str, data: bytes, mime: str) -> str:
        version = f"v{sum(len(v) for v in self.objects.values()) + 1}"
        self.objects.setdefault(key, []).append((version, data, None))
        return version

    def get_latest(self, bucket: str, key: str) -> tuple[bytes, str]:
        version, data, _ = self.objects[key][-1]
        return data, version

    def get_version(self, bucket: str, key: str, version_id: str | None) -> bytes:
        return next(d for v, d, _ in self.objects[key] if v == version_id)

    def retention(self, bucket: str, key: str, version_id: str | None) -> datetime | None:
        return next((u for v, _, u in self.objects[key] if v == version_id), None)

    def versions(self, bucket: str, key: str) -> list[str]:
        return [v for v, _, _ in reversed(self.objects[key])]

    def delete_version(self, bucket: str, key: str, version_id: str) -> None:
        if any(v == version_id and u is not None for v, _, u in self.objects[key]):
            raise PermissionError("object is locked")
        self.objects[key] = [o for o in self.objects[key] if o[0] != version_id]


def test_evidence_pack_exports_verifies_and_catches_a_changed_copy(
    api: TestClient, priya: dict[str, str], engines: Engines, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _MemoryStore()
    for name in (
        "put_retained",
        "put_version",
        "get_latest",
        "get_version",
        "retention",
        "versions",
        "delete_version",
    ):
        monkeypatch.setattr(storage, name, getattr(store, name))
    r = api.post("/api/v1/deals/DT-10482/evidence-packs", headers=priya)
    assert r.status_code == 201, r.text
    pack = r.json()
    assert pack["deal_id"] == "DT-10482" and pack["events"] == 25 and pack["created_by"] == "Priya Shah"
    assert pack["retain_until"][:4] == str(int(pack["created_at"][:4]) + 2)
    zipped = api.get(f"/api/v1/evidence-packs/{pack['id']}/download", headers=priya)
    assert zipped.status_code == 200 and zipped.headers["content-type"] == "application/zip"
    names = sorted(zipfile.ZipFile(io.BytesIO(zipped.content)).namelist())
    assert names == ["SHA256SUMS", "evidence.pdf", "manifest.json"]
    assert hashlib.sha256(zipped.content).hexdigest() == pack["zip_sha256"]
    assert "EVIDENCE_PACK_EXPORTED" in _audit_actions(engines, "DT-10482")
    assert any(p["id"] == pack["id"] for p in api.get("/api/v1/evidence-packs", headers=priya).json())

    ok = api.post(f"/api/v1/evidence-packs/{pack['id']}/verify", headers=priya).json()
    assert ok["status"] == "verified", ok
    assert {c["name"] for c in ok["checks"]} >= {
        "Stored object",
        "Files",
        "Manifest",
        "Retention",
        "Deal hash chain",
        "Merkle proof",
    }

    with Session(engines("owner")) as s:
        row = s.get(EvidencePack, UUID(pack["id"]))
        assert row is not None
        evidence.tamper(row)
        bad = api.post(f"/api/v1/evidence-packs/{pack['id']}/verify", headers=priya).json()
        assert bad["status"] == "mismatch"
        failed = {c["name"] for c in bad["checks"] if not c["ok"]}
        assert failed == {"Stored object", "Files"}
        assert evidence.restore(row) == 1
    assert (
        api.post(f"/api/v1/evidence-packs/{pack['id']}/verify", headers=priya).json()["status"] == "verified"
    )


def test_deal_report_downloads_a_pdf_and_is_logged(
    api: TestClient, priya: dict[str, str], engines: Engines
) -> None:
    r = api.get("/api/v1/deals/DT-10482/report", headers=priya)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert 'filename="deal-report-DT-10482.pdf"' in r.headers["content-disposition"]
    assert r.content.startswith(b"%PDF") and len(r.content) > 2000
    assert "DEAL_REPORT_EXPORTED" in _audit_actions(engines, "DT-10482")
    assert api.get("/api/v1/deals/DT-00000/report", headers=priya).status_code == 404


def test_legal_reviewer_sees_allowed_law_statuses_and_only_legal_can_change_them(
    api: TestClient, priya: dict[str, str]
) -> None:
    r = api.post("/api/v1/auth/demo-login", json={"email": "legal@harborline.example"})
    assert r.status_code == 200, r.text
    dana = {"Authorization": f"Bearer {r.json()['access_token']}"}
    docs = {d["external_id"]: d for d in api.get("/api/v1/regwatch/documents", headers=dana).json()}
    statute = docs["CIV-1784.42"]
    assert statute["legal_status"] == "operative" and statute["next_statuses"] == ["repealed"]
    body = {"to_status": "withdrawn", "effective_on": "2026-12-16", "note": "Court order"}
    url = f"/api/v1/regwatch/documents/{statute['id']}/status"
    assert api.post(url, json=body, headers=priya).status_code == 403
    refused = api.post(url, json=body, headers=dana)  # a statute is repealed, not withdrawn
    assert refused.status_code == 409 and "not allowed" in refused.json()["error"]["message"]


def test_customer_link_shows_plain_terms_and_can_be_revoked(api: TestClient, priya: dict[str, str]) -> None:
    created = api.post("/api/v1/deals/DT-10482/customer-links", headers=priya)
    assert created.status_code == 201, created.text
    link = created.json()
    assert link["status"] == "active" and "/t/" in link["url"] and "<svg" in link["qr_svg"]
    token = link["url"].rsplit("/t/", 1)[1]
    public = api.get(f"/api/v1/public/customer-links/{token}")  # no Authorization header
    assert public.status_code == 200, public.text
    page = public.json()
    assert (page["monthly_payment"], page["total_of_payments"], page["term_months"]) == (547.26, 39402.96, 72)
    assert page["apr"] == 7.9 and page["cash_price"] == 34000.0
    assert {a["name"] for a in page["add_ons"]} == {"GAP", "Service contract"}
    assert all(a["note"] == "Optional – not required" for a in page["add_ons"])  # noqa: RUF001
    assert page["prepared_for"] == "M.A." and not page["three_day_notice"]["applies"]
    text_out = public.text.lower()
    for hidden in ("finding", "buy_rate", "markup", "dealer_cost", "priya", "jordan", "fraud"):
        assert hidden not in text_out, hidden
    assert page["lang"] == "en"
    es = api.get(f"/api/v1/public/customer-links/{token}", params={"lang": "es"}).json()
    assert es["lang"] == "es" and es["monthly_payment"] == page["monthly_payment"]
    assert {a["name"] for a in es["add_ons"]} == {"GAP (cobertura de deuda)", "Contrato de servicio"}
    assert all(a["note"].startswith("Opcional") for a in es["add_ons"])
    assert (
        "Código Civil 1784.43" in es["three_day_notice"]["text"]
        and "cortesía" in es["three_day_notice"]["text"]
    )
    hi = api.get(f"/api/v1/public/customer-links/{token}", params={"lang": "hi"}).json()
    assert hi["lang"] == "hi" and hi["total_of_payments"] == page["total_of_payments"]
    assert {a["name"] for a in hi["add_ons"]} == {"GAP (लोन अंतर कवर)", "सर्विस कॉन्ट्रैक्ट"}
    assert "सिविल कोड 1784.43" in hi["three_day_notice"]["text"]
    assert set(link["qr_svgs"]) == {"en", "es", "zh", "vi", "ko", "tl", "hi", "pa"}
    assert link["qr_svgs"]["en"] == link["qr_svg"] and len(link["qr_svg"]) < 20_000
    assert api.get(f"/api/v1/public/customer-links/{token}", params={"lang": "fr"}).status_code == 422
    listed = api.get("/api/v1/deals/DT-10482/customer-links", headers=priya).json()
    assert any(x["id"] == link["id"] for x in listed) and all("url" not in x for x in listed)
    revoked = api.post(f"/api/v1/customer-links/{link['id']}/revoke", headers=priya)
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    gone = api.get(f"/api/v1/public/customer-links/{token}")
    assert gone.status_code == 404 and "expired or was turned off" in gone.text
    assert api.get("/api/v1/public/customer-links/" + "x" * 32).status_code == 404

    # The web app sends its own network address, so the QR keeps working when the laptop's Wi-Fi address changes.
    lan = api.post(
        "/api/v1/deals/DT-10482/customer-links", headers=priya, json={"base_url": "http://192.168.1.17:5173"}
    )
    assert lan.status_code == 201, lan.text
    assert (
        lan.json()["url"].startswith("http://192.168.1.17:5173/t/") and "<svg" in lan.json()["qr_svgs"]["es"]
    )
    bad = api.post(
        "/api/v1/deals/DT-10482/customer-links", headers=priya, json={"base_url": "javascript:alert(1)"}
    )
    assert bad.status_code == 422


def _ev_deal(api: TestClient, headers: dict[str, str], number: str) -> None:
    """The hero deal up to its terms, as an electric vehicle with no add-ons yet (the guardrail demo's starting point)."""
    dealer = api.get("/api/v1/dealers", headers=headers).json()[0]["id"]
    sc = scenarios.load("dt_10482", dealer_id=dealer)
    pre = []
    for e in sc.events:
        if e.event_type == "TERMS_ACCEPTED":
            break
        payload = dict(e.payload)
        if e.event_type == "DEAL_CREATED":
            payload["deal_number"] = number
        if e.event_type == "VEHICLE_SELECTED":
            payload |= {
                "fuel_type": "ev",
                "has_catalytic_converter": False,
                "vin": "SYNEV0000000" + number[-5:],
            }
        pre.append({"deal_number": number, "event_type": e.event_type, "payload": payload,
                    "occurred_at": e.occurred_at.isoformat(), "actor_id": e.actor_id,
                    "idempotency_key": f"{number}-{e.idempotency_key}", "source": sc.source})  # fmt: skip
    r = api.post("/api/v1/ingest/events", json={"events": pre}, headers={"X-API-Key": KEY})
    assert r.status_code == 200, r.text


def test_agent_guardrail_blocks_an_oil_change_plan_on_an_ev_then_allows_the_fix(
    api: TestClient, priya: dict[str, str], engines: Engines, active_cards: None
) -> None:
    """The pitch demo end to end: an agent with its own API key is blocked with the cited law, removes the plan and is
    allowed; each check is an AGENT_PRECHECK row (actor type ai) in the audit chain; a key without the scope is refused."""
    from app.auth.models import ApiClient
    from app.core.security import sha256_token

    _ev_deal(api, priya, "DT-19001")
    raw = "dt_agent_integration_0123456789abcdef"
    with Session(engines("owner")) as s, s.begin():
        gid = s.execute(text("SELECT dealer_group_id FROM deals WHERE deal_number = 'DT-19001'")).scalar_one()
        s.add(ApiClient(id=new_id(), dealer_group_id=gid, name="Test F&I agent", key_hash=sha256_token(raw),
                        scopes=["precheck:run"]))  # fmt: skip

    # The scripted demo, as a signed-in user.
    demo = api.post("/api/v1/agent/demo", headers=priya, json={"deal_id": "DT-19001"})
    assert demo.status_code == 200, demo.text
    steps = demo.json()["steps"]
    blocked, fixed = steps[1]["check"], steps[3]["check"]
    assert blocked["decision"] == "block" and steps[1]["text"].startswith("BLOCK")
    oil = next(x for x in blocked["reasons"] if x["rule_key"] == "CA.CARS.EV_OIL_CHANGE")
    assert oil["section"] == "§1784.42(a)" and "would not benefit" in oil["quote"] and oil["suggested_fix"]
    assert all(x["rule_key"] != "CA.CARS.EV_OIL_CHANGE" for x in fixed["reasons"])
    assert (
        fixed["decision"] in ("allow", "allow_with_warnings") and blocked["audit_hash"] != fixed["audit_hash"]
    )

    # The agent API with its own key.
    r = api.post("/api/v1/agent/precheck", headers={"X-API-Key": raw},
                 json={"deal_id": "dt-19001", "menu": blocked["menu"], "agent": "pytest agent"})  # fmt: skip
    assert r.status_code == 200, r.text
    assert r.json()["decision"] == "block" and r.json()["agent"] == "pytest agent via Test F&I agent"
    assert (
        api.post(
            "/api/v1/agent/precheck", headers={"X-API-Key": KEY}, json={"deal_id": "DT-19001"}
        ).status_code
        == 403
    )
    assert api.post("/api/v1/agent/precheck", json={"deal_id": "DT-19001"}).status_code == 401
    with Session(engines("owner")) as s:
        rows = s.execute(text("SELECT actor_type FROM audit_log WHERE action = 'AGENT_PRECHECK' "
                              "AND entity_id = (SELECT id FROM deals WHERE deal_number = 'DT-19001')")).all()  # fmt: skip
    assert len(rows) == 3 and {r.actor_type for r in rows} == {"ai"}


def test_conversation_check_needs_all_party_consent(api: TestClient, priya: dict[str, str]) -> None:
    """No consent, no check: the transcript route refuses it, and the audio route refuses it before reading the file."""
    body = {"transcript": "Jordan: The service contract is required for the loan. Customer: OK."}
    r = api.post("/api/v1/deals/DT-10482/conversation", headers=priya, json=body)
    assert r.status_code == 422 and "agreed to be recorded" in r.text
    r = api.post("/api/v1/deals/DT-10482/conversation/audio", headers=priya,
                 files={"file": ("room.mp3", b"not really audio", "audio/mpeg")})  # fmt: skip
    assert r.status_code == 422 and "agreed to be recorded" in r.text


def test_one_click_demo_sign_in(api: TestClient) -> None:
    accounts = api.get("/api/v1/auth/demo-accounts").json()
    by_email = {a["email"]: a for a in accounts}
    assert len(accounts) == 5 and "compliance@harborline.example" in by_email
    jordan = by_email["fimanager@harborline.example"]
    assert jordan["role"] == "F&I Manager" and jordan["rooftop"] == "Harborline Motors San Jose"
    assert jordan["initials"] == "JL" and "password" not in jordan

    r = api.post("/api/v1/auth/demo-login", json={"email": "fimanager@harborline.example"})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["roles"] == ["fi_manager"] and "dt_refresh=" in r.headers["set-cookie"]
    me = api.get("/api/v1/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["name"] == "Jordan Lee"

    # Only the seeded demo addresses: any other user still needs a password.
    stranger = api.post("/api/v1/auth/demo-login", json={"email": "ui.loader@harborline.example"})
    assert stranger.status_code == 401

    off = get_settings().model_copy(update={"demo_quick_login": False})
    api.app.dependency_overrides[get_settings] = lambda: off  # type: ignore[attr-defined]
    try:
        assert api.get("/api/v1/auth/demo-accounts").json() == []
        refused = api.post("/api/v1/auth/demo-login", json={"email": "compliance@harborline.example"})
        assert refused.status_code == 404
    finally:
        del api.app.dependency_overrides[get_settings]  # type: ignore[attr-defined]


def test_run_regwatch_queues_the_next_undrafted_section(api: TestClient, priya: dict[str, str]) -> None:
    before = api.get("/api/v1/regwatch/demo-run", headers=priya)
    assert before.status_code == 200, before.text
    left = before.json()["remaining"]
    run = api.post("/api/v1/regwatch/demo-run", headers=priya)
    if left == 0:
        assert run.status_code == 409
        return
    assert run.status_code == 202, run.text
    assert run.json()["section_ref"].startswith("§") and run.json()["remaining"] == left - 1
    last = api.get("/api/v1/regwatch/demo-run", headers=priya).json()["last"]
    assert last["section_ref"] == run.json()["section_ref"] and last["state"] in ("drafting", "failed")
