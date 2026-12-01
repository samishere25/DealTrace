"""California leginfo: codified section display pages and chaptered bill text (spec 11.1).
The raw HTML is always stored; parse.py extracts the section text."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from app.regwatch.sources import FetchResult, PoliteFetcher

BASE = "https://leginfo.legislature.ca.gov"
CODE_NAMES = {"CIV": "Cal. Civ. Code", "VEH": "Cal. Veh. Code"}
# Sections tracked for v1 (spec 11.1).
TRACKED: tuple[tuple[str, str], ...] = (
    *(("CIV", f"1784.{n}") for n in range(20, 45)),
    ("CIV", "2982"),
    ("CIV", "2982.12"),
    ("CIV", "2985.8"),
    ("VEH", "11709.2"),
)


@dataclass(frozen=True)
class SectionRef:
    law_code: str
    section: str

    @property
    def external_id(self) -> str:
        return f"{self.law_code}-{self.section}"

    @property
    def citation(self) -> str:
        return f"{CODE_NAMES.get(self.law_code, self.law_code)} § {self.section}"

    @property
    def url(self) -> str:
        return f"{BASE}/faces/codes_displaySection.xhtml?lawCode={self.law_code}&sectionNum={self.section}"


def bill_url(bill_id: str) -> str:
    """bill_id like 202520260SB766."""
    return f"{BASE}/faces/billTextClient.xhtml?bill_id={bill_id}"


_JSF_LINK = re.compile(r"mojarra\.jsfcljs\(document\.getElementById\('selectFromMultiples'\),\{([^}]*)\}")
_PAIR = re.compile(r"'([^']+)':'([^']*)'")
_STATE = re.compile(r'name="javax\.faces\.ViewState"[^>]*value="([^"]+)"')
_LABEL = re.compile(r'class="portletNav">\(([^<]+)\)</a>')
_UNTIL = re.compile(r"remain in effect only until ([A-Z][a-z]+ \d{1,2}, \d{4})")
_FROM = re.compile(r"(?:shall )?become operative on ([A-Z][a-z]+ \d{1,2}, \d{4})")


@dataclass(frozen=True)
class SectionVersion:
    label: str  # e.g. "Amended by Stats. 2025, Ch. 354, Sec. 2."
    op_section: str
    result: FetchResult


def operative_window(text: str) -> tuple[date | None, date | None]:
    """(operative from, in effect until) when the section text states them."""

    def parse(m: re.Match[str] | None) -> date | None:
        return datetime.strptime(m.group(1), "%B %d, %Y").date() if m else None

    return parse(_FROM.search(text)), parse(_UNTIL.search(text))


_HISTORY = re.compile(r"\((?:Added|Amended|Repealed and added)[^()]*?by Stats\. (\d{4}), Ch\. (\d+)")
_EFFECTIVE = re.compile(r"Effective ([A-Z][a-z]+ \d{1,2}, \d{4})")


def history_effective_date(text: str) -> date | None:
    """From the section's history note: an explicit 'Effective <date>' wins; otherwise a regular statute of year Y
    takes effect on January 1 of Y + 1 (Cal. Const., art. IV, § 8(c))."""
    explicit = _EFFECTIVE.findall(text)
    if explicit:
        return datetime.strptime(explicit[-1], "%B %d, %Y").date()
    years = [int(y) for y, _ in _HISTORY.findall(text)]
    return date(max(years) + 1, 1, 1) if years else None


class LegInfoClient:
    def __init__(self, fetcher: PoliteFetcher) -> None:
        self.fetcher = fetcher

    def section(
        self, ref: SectionRef, *, etag: str | None = None, last_modified: str | None = None
    ) -> FetchResult:
        return self.fetcher.get(ref.url, etag=etag, last_modified=last_modified)

    def section_versions(self, ref: SectionRef) -> list[SectionVersion]:
        """Every version leginfo lists for a section (several after an act repeals and re-adds it). Each version
        needs a fresh list page, because choosing one invalidates the page's view state."""
        list_url = f"{BASE}/faces/selectFromMultiples.xhtml?lawCode={ref.law_code}&sectionNum={ref.section}"
        first = self.fetcher.get(list_url).content.decode("utf-8", "replace")
        options = [dict(_PAIR.findall(m.group(1))) for m in _JSF_LINK.finditer(first)]
        options = [o for o in options if "op_section" in o]
        labels = _LABEL.findall(first)
        out: list[SectionVersion] = []
        for i, opt in enumerate(options):
            # Each choice needs its own server session: leginfo refuses a second choice on the same session.
            session = PoliteFetcher(min_interval=self.fetcher.min_interval)
            session._last, session._lock = self.fetcher._last, self.fetcher._lock  # share the per-host clock
            try:
                page = session.get(list_url).content.decode("utf-8", "replace")
                state = _STATE.search(page)
                if state is None:
                    continue
                form = {
                    "selectFromMultiples": "selectFromMultiples",
                    "javax.faces.ViewState": state.group(1),
                    **opt,
                }
                res = session.post_form(f"{BASE}/faces/selectFromMultiples.xhtml", form)
            finally:
                session.client.close()
            out.append(
                SectionVersion(
                    labels[i] if i < len(labels) else f"op_section {opt['op_section']}",
                    opt["op_section"],
                    res,
                )
            )
        return out

    def bill(self, bill_id: str) -> FetchResult:
        return self.fetcher.get(bill_url(bill_id))
