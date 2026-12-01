"""Source polls (spec 11.6). With REGWATCH_MODE=replay every poll loads data/regwatch_seed/ instead of the network
(idempotent: unchanged content never creates a version). Live mode uses conditional requests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.storage import docs_bucket, put_bytes
from app.regwatch import legal_status
from app.regwatch.embed import embedder_from
from app.regwatch.ingest import DocDescriptor, Store, ingest
from app.regwatch.models import LegalDocument
from app.regwatch.replay import ensure_sources, load_seed
from app.regwatch.sources import FetchResult, PoliteFetcher
from app.regwatch.sources.ca_leginfo import TRACKED, LegInfoClient, SectionRef
from app.regwatch.sources.federal_register import SEARCH_TERMS, FederalRegisterClient
from app.regwatch.sources.ftc import FtcClient
from app.regwatch.sources.open_states import QUERIES, MissingApiKey, OpenStatesClient

log = structlog.get_logger(__name__)


@dataclass
class PollReport:
    source: str
    mode: str
    documents: int = 0
    new_versions: int = 0
    skipped: list[str] = field(default_factory=list)


def _store() -> Store:
    bucket = docs_bucket()
    return lambda key, data, mime: put_bytes(bucket, key, data, mime)


def poll(
    session: Session, system: str, settings: Settings, fetcher: PoliteFetcher | None = None
) -> PollReport:
    ensure_sources(session)
    embedder = embedder_from(settings)
    if settings.regwatch_mode == "replay":
        r = load_seed(session, store=_store(), embedder=embedder)
        return PollReport(system, "replay", r.documents, r.new_versions)
    fetcher = fetcher or PoliteFetcher()
    report = PollReport(system, "live")
    if system == "ca_leginfo":
        _poll_leginfo(session, LegInfoClient(fetcher), report, embedder)
    elif system == "federal_register":
        _poll_federal_register(session, FederalRegisterClient(fetcher), report, embedder)
    elif system == "open_states":
        key = settings.openstates_api_key.get_secret_value() if settings.openstates_api_key else None
        _poll_open_states(session, OpenStatesClient(fetcher, key), report, embedder)
    elif system == "ftc":
        _poll_ftc(session, FtcClient(fetcher), report, embedder)
    else:
        raise ValueError(f"unknown source {system!r}")
    return report


def _existing(session: Session, external_id: str) -> LegalDocument | None:
    return (
        session.execute(select(LegalDocument).where(LegalDocument.external_id == external_id))
        .scalars()
        .first()
    )


def _poll_leginfo(session: Session, client: LegInfoClient, report: PollReport, embedder: object) -> None:
    for code, num in TRACKED:
        ref = SectionRef(code, num)
        doc = _existing(session, ref.external_id)
        if doc is None:
            report.skipped.append(
                f"{ref.external_id}: not in the seed (sections with several versions are loaded by fetch-seed)"
            )
            continue
        latest = legal_status.latest_version(session, doc.id)
        fr = client.section(ref, etag=latest.http_etag if latest else None,
                            last_modified=latest.http_last_modified if latest else None)  # fmt: skip
        out = ingest(session, DocDescriptor(source_system="ca_leginfo", jurisdiction="US-CA", instrument_type="statute_section",
                                            external_id=ref.external_id, title=doc.title, citation=ref.citation,
                                            official_url=ref.url, parse_kind="leginfo_section", section_number=num),
                     fr, store=_store(), embedder=embedder, is_replay=False)  # type: ignore[arg-type]  # fmt: skip
        report.documents += 1
        report.new_versions += int(out.new_version)


def _poll_federal_register(
    session: Session, client: FederalRegisterClient, report: PollReport, embedder: object
) -> None:
    seen: set[str] = set()
    for term in SEARCH_TERMS:
        for doc in client.search(term):
            if doc.document_number in seen:
                continue
            seen.add(doc.document_number)
            full, _ = client.document(doc.document_number)
            existing = _existing(session, full.external_id)
            body: FetchResult = client.full_text(full)
            status = "published" if full.instrument_type == "final_rule" else "watch"
            pub = date.fromisoformat(full.publication_date) if full.publication_date else None
            d = DocDescriptor(
                source_system="federal_register", jurisdiction="US-FED", instrument_type=full.instrument_type,
                external_id=full.external_id, title=full.title, citation=full.citation, official_url=full.html_url,
                metadata={"rins": full.rins, "cfr_parts": full.cfr_parts, "action": full.action, "abstract": full.abstract,
                          "publication_date": full.publication_date, "document_number": full.document_number},
                initial_status=None if existing else status, initial_effective_on=pub,
                operative_on=date.fromisoformat(full.effective_on) if full.effective_on else None,
            )  # fmt: skip
            out = ingest(session, d, body, store=_store(), embedder=embedder, is_replay=False)  # type: ignore[arg-type]
            report.documents += 1
            report.new_versions += int(out.new_version)


def _poll_open_states(
    session: Session, client: OpenStatesClient, report: PollReport, embedder: object
) -> None:
    try:
        for q in QUERIES:
            for bill in client.bills(q):
                if _existing(session, bill.external_id):
                    continue
                payload = (
                    f"{bill.identifier}: {bill.title}\n\nLatest action: {bill.latest_action or ''}".encode()
                )
                fr = FetchResult(
                    url=bill.url or "",
                    status=200,
                    content=payload,
                    mime_type="text/plain",
                    etag=None,
                    last_modified=None,
                )
                d = DocDescriptor(source_system="open_states", jurisdiction="US-CA", instrument_type="bill",
                                  external_id=bill.external_id, title=f"{bill.identifier}: {bill.title}", official_url=bill.url,
                                  metadata={"openstates_id": bill.openstates_id, "became_law": bill.became_law},
                                  initial_status="chaptered" if bill.became_law else "introduced")  # fmt: skip
                out = ingest(session, d, fr, store=_store(), embedder=embedder, is_replay=False)  # type: ignore[arg-type]
                report.documents += 1
                report.new_versions += int(out.new_version)
    except MissingApiKey as exc:
        report.skipped.append(str(exc))
        log.warning("open_states_skipped", reason="OPENSTATES_API_KEY is not set")


def _poll_ftc(session: Session, client: FtcClient, report: PollReport, embedder: object) -> None:
    for pr in client.press_releases():
        if _existing(session, pr.external_id):
            continue
        fr = FetchResult(url=pr.url, status=200, content=f"{pr.title}\n\n{pr.summary}".encode(), mime_type="text/plain",
                         etag=None, last_modified=None)  # fmt: skip
        d = DocDescriptor(source_system="ftc", jurisdiction="US-FED", instrument_type="enforcement_action",
                          external_id=pr.external_id, title=pr.title, official_url=pr.url, initial_status="watch",
                          metadata={"published": pr.published})  # fmt: skip
        out = ingest(session, d, fr, store=_store(), embedder=embedder, is_replay=False)  # type: ignore[arg-type]
        report.documents += 1
        report.new_versions += int(out.new_version)
