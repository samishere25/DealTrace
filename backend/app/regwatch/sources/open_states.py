"""Open States API v3 (X-API-KEY): California bills on motor vehicle dealers, add-ons and financing (spec 11.1).
Never used as the source of legal text: a bill that became law triggers ingestion of its code sections from
leginfo."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.regwatch.sources import PoliteFetcher

API = "https://v3.openstates.org"
QUERIES = (
    "motor vehicle dealer",
    "vehicle service contract",
    "guaranteed asset protection",
    "auto financing",
)


class MissingApiKey(RuntimeError):
    pass


@dataclass(frozen=True)
class Bill:
    openstates_id: str
    identifier: str  # e.g. SB 766
    session: str
    title: str
    latest_action: str | None
    became_law: bool
    url: str | None

    @property
    def external_id(self) -> str:
        return f"{self.session}{self.identifier.replace(' ', '')}"

    @classmethod
    def from_api(cls, b: dict[str, Any]) -> Bill:
        actions = b.get("actions") or []
        classes = {c for a in actions for c in a.get("classification", [])}
        latest = b.get("latest_action_description") or (actions[-1]["description"] if actions else None)
        return cls(
            openstates_id=b["id"], identifier=b.get("identifier", ""), session=b.get("session", ""),
            title=b.get("title", ""), latest_action=latest,
            became_law=bool(classes & {"became-law", "executive-signature"}) or "chaptered" in (latest or "").lower(),
            url=b.get("openstates_url"),
        )  # fmt: skip


class OpenStatesClient:
    def __init__(self, fetcher: PoliteFetcher, api_key: str | None) -> None:
        self.fetcher = fetcher
        self.api_key = api_key

    def bills(self, query: str, session: str | None = None, per_page: int = 20) -> list[Bill]:
        if not self.api_key:
            raise MissingApiKey("OPENSTATES_API_KEY is not set; add it to backend/.env to poll Open States.")
        params = {"jurisdiction": "ca", "q": query, "per_page": str(per_page), "include": "actions"}
        if session:
            params["session"] = session
        r = self.fetcher.get(f"{API}/bills", params=params, headers={"X-API-KEY": self.api_key})
        return [Bill.from_api(b) for b in json.loads(r.content).get("results", [])]
