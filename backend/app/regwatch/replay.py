"""Replay seed (spec 14.4, phase 5 step 5).

`dealtrace legal fetch-seed` fetches the tracked official documents once (politely) into data/regwatch_seed/ with
their retrieval dates and a manifest. `dealtrace legal load-seed` ingests them in order without the network:
SB 766, the tracked California sections, the FTC CARS Rule (published, then vacated as entered by a person),
then FR 2026-02866, which withdraws the CARS Rule by RIN. Loaded versions get is_replay = true.
The team checks every stored text against leginfo and the Federal Register (spec 16).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import structlog
import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.db import new_id
from app.regwatch import legal_status, parse
from app.regwatch.embed import Embedder
from app.regwatch.ingest import DocDescriptor, IngestOutcome, Store, ingest
from app.regwatch.models import LegalDocument, LegalSource
from app.regwatch.sources import FetchResult, PoliteFetcher
from app.regwatch.sources.ca_leginfo import (
    TRACKED,
    LegInfoClient,
    SectionRef,
    history_effective_date,
    operative_window,
)
from app.regwatch.sources.federal_register import FederalRegisterClient, FrDocument

log = structlog.get_logger(__name__)
SEED = Path(__file__).resolve().parents[2] / "data" / "regwatch_seed"
CARS_OPERATIVE = date(2026, 10, 1)  # Civ. Code §1784.28
CARS_EFFECTIVE = date(2026, 1, 1)  # Stats. 2025, Ch. 354 (SB 766), effective January 1, 2026
SB766_ID = "202520260SB766"
WITHDRAWAL_DOC = "2026-02866"
FIFTH_CIRCUIT_VACATUR = date(2025, 1, 27)

SOURCES: tuple[dict[str, Any], ...] = (
    {"system": "ca_leginfo", "jurisdiction": "US-CA", "name": "California Legislative Information",
     "base_url": "https://leginfo.legislature.ca.gov", "poll_cron": "15 2 * * *",
     "query": {"sections": [f"{c}-{s}" for c, s in TRACKED]}},
    {"system": "federal_register", "jurisdiction": "US-FED", "name": "Federal Register API",
     "base_url": "https://www.federalregister.gov/api/v1", "poll_cron": "0 */6 * * *",
     "query": {"agencies": ["federal-trade-commission", "consumer-financial-protection-bureau"],
               "terms": ["motor vehicle dealers", "Combating Auto Retail Scams", "auto dealers"]}},
    {"system": "open_states", "jurisdiction": "US-CA", "name": "Open States API v3",
     "base_url": "https://v3.openstates.org", "poll_cron": "0 */6 * * *",
     "query": {"jurisdiction": "ca", "q": ["motor vehicle dealer", "vehicle service contract", "guaranteed asset protection"]}},
    {"system": "ftc", "jurisdiction": "US-FED", "name": "FTC press releases",
     "base_url": "https://www.ftc.gov", "poll_cron": "45 2 * * *",
     "query": {"keywords": ["auto dealer", "car dealer", "motor vehicle", "CARS Rule"]}},
    {"system": "internal", "jurisdiction": "POLICY", "name": "Harborline internal policies (not law)",
     "base_url": "file://docs/policies", "poll_cron": None, "query": {}},
)  # fmt: skip


def ensure_sources(session: Session) -> dict[str, LegalSource]:
    out = {}
    for s in SOURCES:
        row = session.execute(select(LegalSource).where(LegalSource.system == s["system"])).scalars().first()
        if row is None:
            row = LegalSource(id=new_id(), **s)
            session.add(row)
        out[s["system"]] = row
    session.flush()
    return out


# --- fetching (network, run once) ------------------------------------------------------------------


def _save(rel: str, data: bytes) -> str:
    path = SEED / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return rel


def _entry(fr: FetchResult, rel: str, **fields: Any) -> dict[str, Any]:
    return {"file": rel, "mime_type": fr.mime_type, "url": fr.url, "etag": fr.etag,
            "last_modified": fr.last_modified, "retrieved_at": clock.now().isoformat(), **fields}  # fmt: skip


def fetch_seed(fetcher: PoliteFetcher | None = None) -> list[dict[str, Any]]:
    fetcher = fetcher or PoliteFetcher(min_interval=2.0)  # gentler than the 1 request/second ceiling
    leg, fed = LegInfoClient(fetcher), FederalRegisterClient(fetcher)
    docs: list[dict[str, Any]] = []

    bill = leg.bill(SB766_ID)
    docs.append(_entry(bill, _save(f"ca/{SB766_ID}.html", bill.content), source="ca_leginfo", instrument_type="bill",
                       external_id=SB766_ID, citation="SB 766 (Stats. 2025, Ch. 354)",
                       title="SB 766: California Combating Auto Retail Scams (CARS) Act", status="chaptered",
                       effective_on=CARS_EFFECTIVE.isoformat(), parse_kind="leginfo_bill"))  # fmt: skip
    for code, num in TRACKED:
        ref = SectionRef(code, num)
        r = leg.section(ref)
        if "selectFromMultiples" in r.url:
            docs.extend(_versioned_sections(leg, ref))
            continue
        text = parse.leginfo_section(r.content.decode("utf-8", "replace"), num)
        if not text.startswith(f"{num}."):
            log.info("section_not_found", section=ref.external_id)
            continue
        is_cars = code == "CIV" and num.startswith("1784.")
        in_force_from = CARS_OPERATIVE if is_cars else history_effective_date(text)
        docs.append(_entry(r, _save(f"ca/{ref.external_id}.html", r.content), source="ca_leginfo",
                           instrument_type="statute_section", external_id=ref.external_id, citation=ref.citation,
                           title=f"{ref.citation}", section_number=num, parse_kind="leginfo_section",
                           status="operative", effective_on=in_force_from.isoformat() if in_force_from else None,
                           enacted_on=CARS_EFFECTIVE.isoformat() if is_cars else None,
                           operative_on=CARS_OPERATIVE.isoformat() if is_cars else None,
                           enacted_by=SB766_ID if is_cars else None))  # fmt: skip

    cars = [d for d in fed.search('"Combating Auto Retail Scams"', per_page=50)
            if d.instrument_type == "final_rule" and "combating auto retail scams" in d.title.lower()
            and not ("withdraw" in d.title.lower() or "withdraw" in (d.action or "").lower())]  # fmt: skip
    cars.sort(key=lambda d: d.publication_date or "")
    if cars:
        full, _ = fed.document(cars[0].document_number)  # search results carry fewer fields (no RINs)
        docs.append(_fr_entry(fed, full, status="published", then=[{
            "status": "vacated", "effective_on": FIFTH_CIRCUIT_VACATUR.isoformat(), "recorded_by_type": "user",
            "note": "Vacated by the Fifth Circuit on 27 Jan 2025 (court decision entered by a person)"}]))  # fmt: skip
    withdrawal, _ = fed.document(WITHDRAWAL_DOC)
    docs.append(_fr_entry(fed, withdrawal, status="published"))

    manifest = {"retrieved_on": clock.now().date().isoformat(),
                "note": "Fetched once by `dealtrace legal fetch-seed`. The team checks each text against the official source.",
                "documents": docs}  # fmt: skip
    (SEED / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True))
    return docs


def _versioned_sections(leg: LegInfoClient, ref: SectionRef) -> list[dict[str, Any]]:
    """A section that SB 766 amended and also repealed-and-added has two texts with different operative windows.
    Each becomes its own document: the old text is operative until its stated end and then repealed; the new
    text is operative from its stated start (user decision 2026-12-01: store both, with dates)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for v in leg.section_versions(ref):
        text = parse.leginfo_section(v.result.content.decode("utf-8", "replace"), ref.section)
        if not text.startswith(f"{ref.section}."):
            log.warning("section_version_not_found", section=ref.external_id, version=v.label)
            continue
        if (
            text in seen
        ):  # the server answered with a version we already have: never store it under a second id
            log.warning("section_version_duplicate", section=ref.external_id, version=v.label)
            continue
        seen.add(text)
        start, until = operative_window(text)
        # The label tells the two texts apart; the stated dates win, and the act's operative date fills a gap.
        is_old = v.label.lower().startswith("amended")
        if is_old and until is None:
            until = CARS_OPERATIVE
        if not is_old and start is None:
            start = CARS_OPERATIVE
        if until is not None:
            ext, status_from, then = f"{ref.external_id}@until-{until.isoformat()}", CARS_EFFECTIVE, [
                {"status": "repealed", "effective_on": until.isoformat(), "recorded_by_type": "system",
                 "note": f"The text says it remains in effect only until {until:%B %-d, %Y}"}]  # fmt: skip
            title = f"{ref.citation} (in effect until {until:%b %-d, %Y})"
        else:
            status_from = start or CARS_EFFECTIVE
            ext, then = f"{ref.external_id}@from-{status_from.isoformat()}", []
            title = f"{ref.citation} (operative from {status_from:%b %-d, %Y})"
        rel = _save(f"ca/{ext.replace('@', '_')}.html", v.result.content)
        out.append(_entry(v.result, rel, source="ca_leginfo", instrument_type="statute_section", external_id=ext,
                          citation=ref.citation, title=title, section_number=ref.section, parse_kind="leginfo_section",
                          status="operative", effective_on=status_from.isoformat(), enacted_on=CARS_EFFECTIVE.isoformat(),
                          operative_on=status_from.isoformat(), enacted_by=SB766_ID, version_label=v.label, then=then))  # fmt: skip
    return out


def _fr_entry(
    fed: FederalRegisterClient, d: FrDocument, *, status: str, then: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    meta_json = json.dumps(d.__dict__, sort_keys=True).encode()
    _save(f"fr/{d.document_number}.json", meta_json)
    body = fed.full_text(d)
    rel = _save(f"fr/{d.document_number}.{'html' if body.mime_type == 'text/html' else 'txt'}", body.content)
    return _entry(body, rel, source="federal_register", instrument_type=d.instrument_type, external_id=d.external_id,
                  citation=d.citation, title=d.title, official_url=d.html_url, status=status,
                  effective_on=d.publication_date, effective_date=d.effective_on, parse_kind="generic",
                  metadata={"rins": d.rins, "cfr_parts": d.cfr_parts, "action": d.action, "abstract": d.abstract,
                            "publication_date": d.publication_date, "document_number": d.document_number},
                  then=then or [])  # fmt: skip


# --- loading (offline) -----------------------------------------------------------------------------


@dataclass
class LoadReport:
    documents: int = 0
    new_versions: int = 0
    sections: int = 0
    embedded: int = 0
    status_changes: int = 0


def _d(v: Any) -> date | None:
    return date.fromisoformat(str(v)) if v else None


def descriptor(e: dict[str, Any]) -> DocDescriptor:
    jurisdiction = "US-CA" if e["source"] == "ca_leginfo" else "US-FED"
    eff = _d(e.get("effective_on"))
    if (
        e["instrument_type"] == "final_rule"
        and e.get("status") == "published"
        and e.get("metadata", {}).get("action")
    ):
        eff = _d(e["metadata"].get("publication_date")) or eff
    return DocDescriptor(
        source_system=e["source"], jurisdiction=jurisdiction, instrument_type=e["instrument_type"],
        external_id=e["external_id"], title=e["title"], citation=e.get("citation"),
        official_url=e.get("official_url") or e.get("url"), parse_kind=e.get("parse_kind", "generic"),
        section_number=e.get("section_number"), metadata=e.get("metadata") or {}, initial_status=e.get("status"),
        initial_effective_on=eff or _d(e.get("retrieved_at", "")[:10]), enacted_on=_d(e.get("enacted_on")),
        operative_on=_d(e.get("operative_on")) or _d(e.get("effective_date")), enacted_by_external_id=e.get("enacted_by"),
    )  # fmt: skip


def load_seed(session: Session, *, store: Store, embedder: Embedder | None) -> LoadReport:
    manifest = yaml.safe_load((SEED / "manifest.yaml").read_text())
    ensure_sources(session)
    report = LoadReport()
    for e in manifest["documents"]:
        raw = (SEED / e["file"]).read_bytes()
        fr = FetchResult(url=e["url"], status=200, content=raw, mime_type=e["mime_type"], etag=e.get("etag"),
                         last_modified=e.get("last_modified"))  # fmt: skip
        retrieved = datetime.fromisoformat(e["retrieved_at"]) if e.get("retrieved_at") else None
        out: IngestOutcome = ingest(session, descriptor(e), fr, store=store, embedder=embedder, is_replay=True,
                                    retrieved_at=retrieved.astimezone(UTC) if retrieved else None)  # fmt: skip
        report.documents += 1
        report.new_versions += int(out.new_version)
        report.sections += out.sections
        report.embedded += out.embedded
        report.status_changes += len(out.status_changes)
        if out.new_version and out.version is not None:
            for step in e.get("then", []):
                doc = session.get(LegalDocument, out.document.id)
                assert doc is not None
                if doc.legal_status == step["status"]:
                    continue
                legal_status.change_status(session, doc, step["status"], effective_on=date.fromisoformat(step["effective_on"]),
                                           evidence_version_id=out.version.id, recorded_by_type=step.get("recorded_by_type", "system"))  # fmt: skip
                report.status_changes += 1
    return report
