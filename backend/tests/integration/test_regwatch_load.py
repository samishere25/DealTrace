"""Phase 5 "Done when" against real Postgres: load-seed makes Civ. Code §1784.28 operative from 2026-10-01 and the FTC
CARS Rule withdrawn on 2026-02-12 with FR 2026-02866 as evidence; a second load creates no new versions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.regwatch.models import (
    DocumentSection,
    DocumentVersion,
    LegalDocument,
    LegalStatusHistory,
    WatchlistItem,
)
from app.regwatch.replay import load_seed

pytestmark = pytest.mark.integration
Engines = Callable[[str], Engine]
stored: dict[str, bytes] = {}


def _store(key: str, data: bytes, mime: str) -> None:
    stored[key] = data


def test_load_seed_statuses_and_idempotency(engines: Engines) -> None:
    with Session(engines("app")) as s, s.begin():
        first = load_seed(s, store=_store, embedder=None)
    # Other test modules may have loaded the seed already on this shared database: then nothing is new.
    assert (
        first.documents >= 22
        and first.new_versions in (0, 22)
        and (first.new_versions == 0 or first.sections > 300)
    )

    with Session(engines("app")) as s:
        civ = s.execute(select(LegalDocument).where(LegalDocument.external_id == "CIV-1784.28")).scalar_one()
        assert (civ.legal_status, civ.operative_on) == ("operative", date(2026, 10, 1))
        cars = s.execute(
            select(LegalDocument).where(LegalDocument.external_id == "FR-2023-27997")
        ).scalar_one()
        assert (cars.legal_status, cars.ended_on) == ("withdrawn", date(2026, 2, 12))
        last = s.execute(select(LegalStatusHistory).where(LegalStatusHistory.document_id == cars.id)
                         .order_by(LegalStatusHistory.recorded_at.desc()).limit(1)).scalar_one()  # fmt: skip
        evidence = s.get(DocumentVersion, last.evidence_document_version_id)
        assert evidence is not None
        evidence_doc = s.get(LegalDocument, evidence.document_id)
        assert evidence_doc is not None and evidence_doc.external_id == "FR-2026-02866"
        old_2982 = s.execute(
            select(LegalDocument).where(LegalDocument.external_id == "CIV-2982@until-2026-10-01")
        ).scalar_one()
        assert (old_2982.legal_status, old_2982.ended_on) == ("repealed", date(2026, 10, 1))
        assert (
            s.execute(select(DocumentSection).where(DocumentSection.section_ref == "§1784.40(a)"))
            .scalars()
            .first()
            is not None
        )
        assert s.execute(select(DocumentVersion).where(DocumentVersion.is_replay.is_(False))).first() is None
        if first.new_versions == 22:  # a fresh load here: the seed holds only enacted law and final rules
            assert s.execute(select(WatchlistItem)).first() is None

    with Session(engines("app")) as s, s.begin():
        again = load_seed(s, store=_store, embedder=None)
    assert again.new_versions == 0  # unchanged content never creates a version
