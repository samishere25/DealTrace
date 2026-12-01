"""Federal Register API (no key): FTC and CFPB documents on motor-vehicle sales and financing (spec 11.1).
RULE -> final_rule, PRORULE -> proposed_rule, NOTICE -> notice. RINs and CFR parts go in legal_documents.metadata."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.regwatch.sources import FetchResult, PoliteFetcher

API = "https://www.federalregister.gov/api/v1"
TYPE_MAP = {"Rule": "final_rule", "Proposed Rule": "proposed_rule", "Notice": "notice"}
AGENCIES = ("federal-trade-commission", "consumer-financial-protection-bureau")
SEARCH_TERMS = ('"motor vehicle dealers"', '"Combating Auto Retail Scams"', '"auto dealers"')
FIELDS = (
    "document_number", "title", "type", "abstract", "publication_date", "effective_on", "html_url",
    "body_html_url", "raw_text_url", "regulation_id_numbers", "cfr_references", "action", "agencies",
)  # fmt: skip


@dataclass(frozen=True)
class FrDocument:
    document_number: str
    title: str
    instrument_type: str
    publication_date: str | None
    effective_on: str | None
    html_url: str
    body_html_url: str | None
    raw_text_url: str | None
    rins: list[str]
    cfr_parts: list[str]
    action: str | None
    abstract: str | None

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> FrDocument:
        cfr = [
            f"{c.get('title')} CFR {c.get('part')}" for c in d.get("cfr_references") or [] if c.get("part")
        ]
        return cls(
            document_number=d["document_number"], title=d.get("title") or "", instrument_type=TYPE_MAP.get(d.get("type") or "", "notice"),
            publication_date=d.get("publication_date"), effective_on=d.get("effective_on"), html_url=d.get("html_url") or "",
            body_html_url=d.get("body_html_url"), raw_text_url=d.get("raw_text_url"),
            rins=list(d.get("regulation_id_numbers") or []), cfr_parts=cfr, action=d.get("action"), abstract=d.get("abstract"),
        )  # fmt: skip

    @property
    def external_id(self) -> str:
        return f"FR-{self.document_number}"

    @property
    def citation(self) -> str:
        return f"FR Doc. {self.document_number}"


class FederalRegisterClient:
    def __init__(self, fetcher: PoliteFetcher) -> None:
        self.fetcher = fetcher

    def document(self, number: str) -> tuple[FrDocument, FetchResult]:
        r = self.fetcher.get(f"{API}/documents/{number}.json")  # a single document returns every field
        data = json.loads(r.content)
        return FrDocument.from_api(data), r

    def search(self, term: str, *, per_page: int = 20) -> list[FrDocument]:
        params: dict[str, str] = {"conditions[term]": term, "order": "newest", "per_page": str(per_page)}
        for i, agency in enumerate(AGENCIES):
            params[f"conditions[agencies][{i}]"] = agency
        r = self.fetcher.get(f"{API}/documents.json", params=params)
        return [FrDocument.from_api(d) for d in json.loads(r.content).get("results", [])]

    def full_text(self, doc: FrDocument) -> FetchResult:
        url = doc.body_html_url or doc.raw_text_url or doc.html_url
        return self.fetcher.get(url)
