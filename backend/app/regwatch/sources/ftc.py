"""FTC press releases: auto-dealer enforcement and rule news (spec 11.1). RSS when available; keyword filter.
Items become enforcement_action documents and watchlist items (context only; no rule cards in v1)."""

from __future__ import annotations

from dataclasses import dataclass

import feedparser

from app.regwatch.sources import PoliteFetcher

FEED = "https://www.ftc.gov/feeds/press-release-consumer-protection.xml"
KEYWORDS = ("auto dealer", "car dealer", "auto dealership", "motor vehicle", "cars rule", "add-on")


@dataclass(frozen=True)
class PressRelease:
    title: str
    url: str
    published: str | None
    summary: str

    @property
    def external_id(self) -> str:
        return "FTC-" + self.url.rstrip("/").rsplit("/", 1)[-1][:120]


def relevant(title: str, summary: str) -> bool:
    text = f"{title} {summary}".lower()
    return any(k in text for k in KEYWORDS)


class FtcClient:
    def __init__(self, fetcher: PoliteFetcher) -> None:
        self.fetcher = fetcher

    def press_releases(self) -> list[PressRelease]:
        r = self.fetcher.get(FEED)
        feed = feedparser.parse(r.content)
        out = []
        for e in feed.entries:
            title, summary = str(e.get("title", "")), str(e.get("summary", ""))
            if relevant(title, summary):
                out.append(PressRelease(title, str(e.get("link", "")), e.get("published"), summary))
        return out
