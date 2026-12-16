"""The three deal-desk features without a database: the pre-sign simulation, Merkle inclusion proofs, the evidence
pack's ZIP and PDF, and the customer QR helpers."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from app.customer import service as customer
from app.customer.models import CustomerLink
from app.dms_sim import scenarios
from app.events import catalog
from app.events.checkpoints import merkle_proof, merkle_root, root_from_proof
from app.events.projector import ProjectorEvent, replay
from app.evidence import service as evidence
from app.finance.whatif import loan_figures
from app.presign import service as presign
from app.presign.fixes import BY_RULE, suggested_fix
from app.presign.schemas import DraftMenu, MenuProduct
from app.rules.card_schema import LAW_LABEL

GOLD_KEYS = {
    "CA.CARS.LOWER_PAYMENT_WARNING", "CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE", "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE",
    "CA.CARS.THREE_DAY_CANCEL_NOTICE", "CA.CARS.VSC_VOID_PREEXISTING", "CA.CARS.CAT_MARKING_NO_CONVERTER",
    "CA.CARS.NITROGEN_LOW_PURITY", "CA.CARS.PAINT_PROTECTION_VOIDS_WARRANTY", "CA.CARS.EV_OIL_CHANGE",
    "DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED", "DT.POLICY.DUPLICATE_COVERAGE", "DT.POLICY.FEE_AFTER_PRICE_ACCEPTED",
    "DT.POLICY.GAP_NO_POSSIBLE_PAYOUT", "DT.POLICY.RATE_UP_AFTER_APPROVAL", "DT.POLICY.PAYMENT_MASKING",
    "DT.POLICY.RATE_CHANGE_NO_REASON", "DT.POLICY.VSC_WARRANTY_OVERLAP",
}  # fmt: skip


def hero_events() -> list[ProjectorEvent]:
    sc = scenarios.load("dt_10482", dealer_id="0193a000-0000-7000-8000-0000000000d1")
    return [ProjectorEvent(e.seq, e.event_type, catalog.normalise(e.event_type, e.payload), e.occurred_at, f"e{e.seq}")
            for e in sc.events]  # fmt: skip


# --- pre-signing guard -----------------------------------------------------------------------------------------------


def test_every_active_card_has_a_written_fix() -> None:
    assert set(BY_RULE) == GOLD_KEYS
    assert "reason code" in suggested_fix("XX.NEW.RULE", "records")
    assert suggested_fix("XX.NEW.RULE", "unknown_category")
    assert all("fraud" not in text.lower() for text in BY_RULE.values())


def test_current_menu_is_the_hero_deal_as_signed() -> None:
    menu = presign.current_menu(hero_events())
    assert (menu.apr, menu.term_months, menu.down_payment) == (Decimal("7.900"), 72, Decimal("6000.00"))
    assert {(p.product_type, p.price) for p in menu.products} == {
        ("GAP", Decimal("900.00")),
        ("VSC", Decimal("2400.00")),
    }
    assert menu.compares_lower_payment is True
    assert menu.disclosures == ["total_price", "addon_not_required", "total_of_payments"]


def test_simulation_moves_the_menu_before_a_hypothetical_acceptance() -> None:
    events = hero_events()
    sim = presign.simulate(events, presign.current_menu(events))
    pre = presign.pre_sign(events)
    assert [e.event_type for e in sim[: len(pre)]] == [e.event_type for e in pre]
    added = [e.event_type for e in sim[len(pre):]]  # fmt: skip
    assert added[0] == "PRODUCT_MENU_PRESENTED" and added[-1] == "TERMS_ACCEPTED"
    assert added.count("PRODUCT_ADDED") == 2 and "TERM_CHANGED" in added and "CONTRACT_SIGNED" not in added
    assert [e.seq for e in sim] == list(range(1, len(sim) + 1))
    assert all(
        a.occurred_at < b.occurred_at for a, b in zip(sim[len(pre) - 1 :], sim[len(pre) :], strict=False)
    )
    # Every product is added before the (hypothetical) acceptance, with consent, so the late-add-on check cannot fire.
    added_products = [e for e in sim if e.event_type == "PRODUCT_ADDED"]
    assert all(e.payload["consent"]["method"] == "e_signature" for e in added_products)
    # The same numbers as the signed deal: 547.26 a month, 39,402.96 in total.
    final = replay(sim)[-1].computed
    assert (final["monthly_payment"], final["total_of_payments"]) == ("547.26", "39402.96")


def test_simulation_records_changes_and_disclosures_from_the_menu() -> None:
    events = hero_events()
    menu = DraftMenu(apr=Decimal("7.900"), term_months=60, down_payment=Decimal("6000.00"),
                     products=[MenuProduct(product_type="GAP", price=Decimal("700.00"))],
                     disclosures=["lower_payment_warning"], reason_code="CUSTOMER_REQUEST")  # fmt: skip
    sim = presign.simulate(events, menu)
    types = [e.event_type for e in sim]
    assert (
        "TERM_CHANGED" not in types and "RATE_CHANGED" not in types
    )  # 60 months and 7.9% are the pre-sign terms
    assert (
        sum(
            e.event_type == "DISCLOSURE_PRESENTED" and e.payload["disclosure_type"] == "lower_payment_warning"
            for e in sim
        )
        == 1
    )
    assert next(e for e in sim if e.event_type == "PRODUCT_ADDED").payload["price"] == "700.00"
    expected = loan_figures(Decimal("28700.00"), Decimal("7.900"), 60)[
        "monthly_payment"
    ]  # 34,000 + 700 - 6,000
    assert replay(sim)[-1].computed["monthly_payment"] == str(expected)
    assert presign.menu_sha(menu) == presign.menu_sha(DraftMenu.model_validate(menu.model_dump(mode="json")))


# --- Merkle inclusion proofs -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", [1, 2, 3, 4, 5, 7, 8, 9, 16])
def test_every_leaf_proves_into_the_root(size: int) -> None:
    leaves = [f"{i:064x}" for i in range(size)]
    root = merkle_root(leaves)
    for i in range(size):
        assert root_from_proof(leaves[i], merkle_proof(leaves, i)) == root
    if size > 1:
        assert root_from_proof("f" * 64, merkle_proof(leaves, 0)) != root


# --- evidence pack -------------------------------------------------------------------------------------------------


def pack_data() -> evidence.PackData:
    leaves = ["a" * 64, "b" * 64, "c" * 64]
    proof = merkle_proof(leaves, 1)
    return evidence.PackData(
        deal_number="DT-10482", dealer="Harborline Motors San Jose, San Jose", customer_initials="MA", status="contracted",
        vehicle="2026 Toyota RAV4 XLE (new)",
        versions=[{"version": 1, "seq": 12, "apr": "7.900", "term_months": 60, "amount_financed": "28000.00",
                   "monthly_payment": "566.40", "total_of_payments": "33984.00"}],
        findings=[{"id": "F-2584", "title": "Lower payment offered without the total-cost warning", "severity": "medium",
                   "lane": "law", "label": LAW_LABEL, "status": "open",
                   "rule": "CA.CARS.LOWER_PAYMENT_WARNING v1", "explanation": "No warning was recorded.", "exposure": None,
                   "effective_from": "2026-10-01",
                   "citations": [{"document": "CIV-1784.41", "section": "§1784.41(d)", "quote": "lower monthly payments often increase the total"}]}],
        prechecks=[{"at": "2026-12-04T18:00:00+00:00", "action": "PRECHECK_OVERRIDDEN", "actor": "Jordan Lee", "status": "red",
                    "rule_keys": ["CA.CARS.LOWER_PAYMENT_WARNING"], "reason": "Customer asked for the longer term in writing.", "hash": "d" * 64}],
        events=[{"seq": 1, "at": "2026-10-20T16:31:12+00:00", "type": "DEAL_CREATED", "hash": "b" * 64, "prev_hash": "0" * 64}],
        chain={"status": "verified", "events": 1, "checked": 1, "head_hash": "b" * 64, "head_seq": 1, "algorithm": "sha256"},
        merkle={"algorithm": "sha256-merkle-v1", "checkpoint_id": None, "up_to_global_position": 3, "merkle_root": merkle_root(leaves),
                "leaf": "b" * 64, "leaf_index": 1, "leaf_count": 3, "proof": [{"sibling": s, "side": d} for s, d in proof], "verified": True},
        rule_versions=["CA.CARS.LOWER_PAYMENT_WARNING v1"],
        decisions=[{"finding": "F-2584", "at": "2026-12-06T12:07:53+00:00", "decision": "escalated", "by": "Priya Shah",
                    "note": "Check the total-cost warning.", "reason_code": None, "escalated_to": "Dana Brooks"}],
    )  # fmt: skip


def built() -> evidence.Built:
    now = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)
    return evidence.build(pack_data(), pack_id=uuid4(), created_at=now, retain_until=evidence.add_years(now, 2),
                          created_by="Priya Shah")  # fmt: skip


def test_pack_holds_pdf_manifest_and_sums_that_check_out() -> None:
    b = built()
    z = zipfile.ZipFile(io.BytesIO(b.zip_bytes))
    assert sorted(z.namelist()) == ["SHA256SUMS", "evidence.pdf", "manifest.json"]
    pdf = z.read("evidence.pdf")
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
    manifest = json.loads(z.read("manifest.json"))
    assert manifest == b.manifest and manifest["retain_until"].startswith("2028-12-04")
    assert manifest["files"][0]["sha256"] == evidence.sha256(pdf)
    assert manifest["decisions"] == [
        {"finding": "F-2584", "decision": "escalated", "at": "2026-12-06T12:07:53+00:00"}
    ]
    assert all(c.ok for c in evidence.check_zip(b.zip_bytes, b.manifest))


def test_a_changed_file_is_a_mismatch() -> None:
    b = built()
    z = zipfile.ZipFile(io.BytesIO(b.zip_bytes))
    files = [(n, z.read(n) + (b"\n% edited\n" if n == "evidence.pdf" else b"")) for n in z.namelist()]
    checks = {c.name: c for c in evidence.check_zip(evidence._zip(files), b.manifest)}
    assert not checks["Files"].ok and "evidence.pdf" in checks["Files"].detail
    assert not evidence.check_zip(b"not a zip", b.manifest)[0].ok


def test_add_years_handles_a_leap_day() -> None:
    assert evidence.add_years(datetime(2028, 2, 29, tzinfo=UTC), 2) == datetime(2030, 2, 28, tzinfo=UTC)


# --- customer QR ----------------------------------------------------------------------------------------------------


def test_qr_is_an_svg_and_tokens_are_hashed() -> None:
    svg = customer.qr_svg("http://192.168.1.20:5173/t/abcdefghijklmnopqrstuvwxyz012345")
    assert svg.lstrip().startswith("<?xml") and "<svg" in svg and "rect" in svg
    assert customer.token_sha("x") == "2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881"


def test_every_page_language_has_every_server_text() -> None:
    from app.customer.texts import LANGS, PRODUCT_NAMES, TEXT

    assert set(TEXT) == set(LANGS) and set(PRODUCT_NAMES) == set(LANGS) - {"en"}
    for lang in LANGS:
        assert set(TEXT[lang]) == set(TEXT["en"]), lang
        assert "{limit}" in TEXT[lang]["not_applies"] and "{why}" in TEXT[lang]["not_applies"], lang
        assert "{limit}" in TEXT[lang]["limit"], lang
        assert "3-Day Right to Cancel" in TEXT[lang]["applies"], lang  # the form keeps its English name
        if lang != "en":
            assert set(PRODUCT_NAMES[lang]) == set(customer.PRODUCT_NAMES), lang
            assert TEXT[lang]["applies"] != TEXT["en"]["applies"], lang
    assert customer.product_name("VSC", "hi") == "सर्विस कॉन्ट्रैक्ट"
    assert customer.product_name("UNKNOWN", "ko") == "UNKNOWN"
    assert set(customer.qr_svgs("http://x/t/abc")) == set(LANGS)


def test_link_status() -> None:
    now = datetime(2026, 12, 4, tzinfo=UTC)
    link = CustomerLink(id=uuid4(), dealer_group_id=uuid4(), deal_id=uuid4(), token_sha256="0" * 64, created_by=uuid4(),
                        created_at=now, expires_at=now + timedelta(days=30))  # fmt: skip
    assert link.status(now) == "active" and link.status(now + timedelta(days=31)) == "expired"
    link.revoked_at, link.revoked_by = now, uuid4()
    assert link.status(now) == "revoked"


class _NoRules:
    def execute(self, *_: Any) -> Any:
        class R:
            def scalars(self) -> list[Any]:
                return []

        return R()


def test_three_day_notice_text() -> None:
    new = customer._three_day(_NoRules(), "new", Decimal("34000"))  # type: ignore[arg-type]
    used = customer._three_day(_NoRules(), "used", Decimal("18000"))  # type: ignore[arg-type]
    assert not new["applies"] and "new" in new["text"] and "1784.43" in new["text"]
    assert used["applies"] and "3-Day Right to Cancel" in used["text"]


def test_three_day_notice_and_names_in_spanish() -> None:
    new = customer._three_day(_NoRules(), "new", Decimal("34000"), "es")  # type: ignore[arg-type]
    used = customer._three_day(_NoRules(), "used", Decimal("18000"), "es")  # type: ignore[arg-type]
    assert not new["applies"] and "Este vehículo es nuevo" in new["text"] and "1784.43" in new["text"]
    assert used["applies"] and "3 días" in used["text"] and "cortesía" in used["text"]
    assert set(customer.TEXT["es"]) == set(customer.TEXT["en"])
    assert (
        customer.product_name("VSC", "es") == "Contrato de servicio"
        and customer.product_name("VSC") != "Contrato de servicio"
    )
    assert customer.product_name("UNKNOWN", "es") == "UNKNOWN"
