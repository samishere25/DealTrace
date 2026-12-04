"""RegWatch without a database: parsing the stored official texts, sections, dates, the status machine, the
polite fetcher (respx) and the replay manifest."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
import respx
import yaml

from app.regwatch import legal_status, parse, sections
from app.regwatch.embed import keyword_relevance
from app.regwatch.replay import SEED, descriptor
from app.regwatch.sources import PoliteFetcher
from app.regwatch.sources.ca_leginfo import history_effective_date, operative_window
from app.regwatch.sources.federal_register import FrDocument
from app.regwatch.sources.ftc import relevant


@pytest.fixture(scope="module")
def manifest() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load((SEED / "manifest.yaml").read_text())


# --- parsing the stored official texts --------------------------------------------------------------


def test_leginfo_section_text_from_the_stored_page() -> None:
    html = (SEED / "ca" / "CIV-1784.28.html").read_text()
    text = parse.leginfo_section(html, "1784.28")
    assert text.startswith("1784.28. This title shall become operative on October 1, 2026.")
    assert "Stats. 2025, Ch. 354" in text  # the history note is kept
    assert "DIVISION 3" not in text  # the code hierarchy above the section is not


def test_dates_from_section_text() -> None:
    assert operative_window("This title shall become operative on October 1, 2026.") == (
        date(2026, 10, 1),
        None,
    )
    old = (
        "(s) This section shall remain in effect only until October 1, 2026, and as of that date is repealed."
    )
    assert operative_window(old) == (None, date(2026, 10, 1))
    assert history_effective_date(
        "(Amended by Stats. 2024, Ch. 853, Sec. 16. (AB 3281) Effective January 1, 2025.)"
    ) == date(2025, 1, 1)
    assert history_effective_date("(Added by Stats. 2019, Ch. 12, Sec. 1.)") == date(2020, 1, 1)
    assert history_effective_date("no note") is None


# --- sections ---------------------------------------------------------------------------------------

SAMPLE = (
    "1784.99. A dealer shall not do the following:\n\n"
    "(a) Charge for an add-on product unless both:\n\n"
    "(1) The product benefits the consumer.\n\n"
    "(2) The consumer agrees:\n\n"
    "(A) In writing.\n\n"
    "(i) Separately.\n\n"
    "(b) Misrepresent the price.\n\n"
    "(Added by Stats. 2025, Ch. 354, Sec. 1. (SB 766) Effective January 1, 2026.)"
)


def test_ca_subdivisions_nest_with_offsets() -> None:
    secs = {s.ref: s for s in sections.split_ca_section("1784.99", SAMPLE)}
    assert list(secs) == ["§1784.99", "§1784.99(a)", "§1784.99(a)(1)", "§1784.99(a)(2)", "§1784.99(a)(2)(A)",
                          "§1784.99(a)(2)(A)(i)", "§1784.99(b)"]  # fmt: skip
    assert secs["§1784.99(a)(2)(A)"].parent_ref == "§1784.99(a)(2)"
    assert secs["§1784.99(a)(1)"].text(SAMPLE) == "(1) The product benefits the consumer."
    a = secs["§1784.99(a)"].text(SAMPLE)
    assert a.startswith("(a) Charge") and a.endswith("(i) Separately.")
    assert secs["§1784.99(b)"].text(SAMPLE) == "(b) Misrepresent the price."  # stops before the history note
    for s in secs.values():
        assert SAMPLE[s.char_start : s.char_end] == s.text(SAMPLE)


def test_inline_markers_and_letter_i() -> None:
    text = "1784.98. Rules.\n\n(a) (1) First.\n\n(2) Second.\n\n(h) Eight.\n\n(i) Nine."
    refs = [s.ref for s in sections.split_ca_section("1784.98", text)]
    assert refs == [
        "§1784.98",
        "§1784.98(a)",
        "§1784.98(a)(1)",
        "§1784.98(a)(2)",
        "§1784.98(h)",
        "§1784.98(i)",
    ]


def test_stored_cars_sections_split(manifest: dict) -> None:  # type: ignore[type-arg]
    html = (SEED / "ca" / "CIV-1784.40.html").read_text()
    text = parse.leginfo_section(html, "1784.40")
    refs = [s.ref for s in sections.split_ca_section("1784.40", text)]
    assert refs[:3] == ["§1784.40", "§1784.40(a)", "§1784.40(b)"] and "§1784.40(m)" in refs


def test_federal_cfr_sections() -> None:
    text = "Preamble.\n\n§ 463.1 Scope.\n\nText one.\n\n§ 463.2 Definitions.\n\nText two."
    secs = sections.split_federal(text)
    assert [s.ref for s in secs] == ["document", "§ 463.1", "§ 463.2"]
    assert secs[1].text(text).endswith("Text one.") and secs[2].heading == "Definitions."


# --- status machine ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("instrument", "frm", "to", "ok"),
    [
        ("statute_section", None, "operative", True), ("statute_section", None, "enacted", True),
        ("statute_section", "enacted", "operative", True), ("statute_section", "operative", "repealed", True),
        ("statute_section", "repealed", "operative", False), ("statute_section", "operative", "withdrawn", False),
        ("final_rule", None, "published", True), ("final_rule", "published", "vacated", True),
        ("final_rule", "vacated", "withdrawn", True), ("final_rule", "withdrawn", "effective", False),
        ("bill", "introduced", "chaptered", True), ("bill", "chaptered", "failed", False),
        ("notice", None, "watch", True), ("notice", None, "operative", False),
    ],
)  # fmt: skip
def test_transitions(instrument: str, frm: str | None, to: str, ok: bool) -> None:
    assert legal_status.allowed(instrument, frm, to) is ok


def test_court_decisions_are_human_only() -> None:
    assert ("published", "vacated") in legal_status.HUMAN_ONLY
    assert legal_status.is_withdrawal("Withdrawal of the CARS Rule", None, None)
    assert not legal_status.is_withdrawal(
        "Combating Auto Retail Scams Trade Regulation Rule", "Final rule.", None
    )


# --- the replay manifest ----------------------------------------------------------------------------


def test_manifest_matches_the_spec_ground_truth(manifest: dict) -> None:  # type: ignore[type-arg]
    docs = {d["external_id"]: d for d in manifest["documents"]}
    cars = [k for k in docs if k.startswith("CIV-1784.")]
    # The DMV manual's dealer sections: 1784.20-23, .28, .30-31, .40-44.
    assert sorted(cars) == sorted(f"CIV-1784.{n}" for n in (20, 21, 22, 23, 28, 30, 31, 40, 41, 42, 43, 44))
    for k in cars:
        d = descriptor(docs[k])
        assert (d.initial_status, d.operative_on, d.enacted_by_external_id) == (
            "operative",
            date(2026, 10, 1),
            "202520260SB766",
        )
    for sec in ("CIV-2982", "CIV-2985.8", "VEH-11709.2"):  # SB 766 amended and also repealed-and-added these
        assert f"{sec}@until-2026-10-01" in docs and f"{sec}@from-2026-10-01" in docs
        assert docs[f"{sec}@until-2026-10-01"]["then"][0]["status"] == "repealed"
    assert descriptor(docs["CIV-2982.12"]).initial_effective_on == date(2025, 1, 1)


def test_manifest_withdrawal_chain(manifest: dict) -> None:  # type: ignore[type-arg]
    docs = {d["external_id"]: d for d in manifest["documents"]}
    cars_rule, withdrawal = docs["FR-2023-27997"], docs["FR-2026-02866"]
    assert [t["status"] for t in cars_rule["then"]] == ["vacated"]
    assert (
        "16 CFR 463" in cars_rule["metadata"]["cfr_parts"]
        and "16 CFR 463" in withdrawal["metadata"]["cfr_parts"]
    )
    d = descriptor(withdrawal)
    assert d.initial_effective_on == date(2026, 2, 12)
    assert legal_status.is_withdrawal(d.title, d.metadata.get("action"), d.metadata.get("abstract"))


# --- sources ----------------------------------------------------------------------------------------


@respx.mock
def test_fetcher_retries_429_then_succeeds() -> None:
    route = respx.get("https://example.test/doc").mock(
        side_effect=[httpx.Response(429), httpx.Response(200, text="ok", headers={"etag": '"v1"'})]
    )
    f = PoliteFetcher(min_interval=0)
    r = f.get("https://example.test/doc")
    assert r.status == 200 and r.etag == '"v1"' and route.call_count == 2


@respx.mock
def test_fetcher_sends_conditional_headers_and_reports_unchanged() -> None:
    route = respx.get("https://example.test/doc").mock(return_value=httpx.Response(304))
    r = PoliteFetcher(min_interval=0).get(
        "https://example.test/doc", etag='"v1"', last_modified="Mon, 01 Dec 2026 00:00:00 GMT"
    )
    assert r.unchanged and r.content == b""
    sent = route.calls.last.request.headers
    assert sent["if-none-match"] == '"v1"' and "DealTrace" in sent["user-agent"]


@respx.mock
def test_fetcher_is_polite_per_host() -> None:
    import time

    respx.get("https://slow.test/a").mock(return_value=httpx.Response(200))
    f = PoliteFetcher(min_interval=0.2)
    t0 = time.monotonic()
    f.get("https://slow.test/a")
    f.get("https://slow.test/a")
    assert time.monotonic() - t0 >= 0.2


def test_fr_mapping_and_relevance() -> None:
    d = FrDocument.from_api({"document_number": "2026-02866", "title": "Withdrawal of the CARS Rule", "type": "Rule",
                             "regulation_id_numbers": ["3084-AB60"], "cfr_references": [{"title": 16, "part": 463}]})  # fmt: skip
    assert (d.instrument_type, d.external_id, d.cfr_parts) == ("final_rule", "FR-2026-02866", ["16 CFR 463"])
    assert relevant("FTC sends warning letters to 97 auto dealers", "")
    assert not relevant("FTC settles data broker case", "")
    assert (
        keyword_relevance(
            "Dealer add-on products, GAP and service contract pricing for motor vehicle financing"
        )
        >= 0.8
    )
    assert keyword_relevance("Hospital billing") == 0.0


def test_relevance_falls_back_to_keywords_when_the_embedding_service_fails() -> None:
    from app.regwatch.embed import relevance

    class Refusing:
        model = "test-embedder"

        def embed(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("402 Payment Required")

    from structlog.testing import capture_logs

    with capture_logs() as logs:
        score, reason = relevance("Vehicle add-on products and GAP waiver disclosure", Refusing())
    assert [entry["event"] for entry in logs] == ["relevance_embedding_failed"]
    assert reason == "keyword match (embedding service unavailable)"
    assert 0.0 <= score <= 1.0


def test_no_embedder_is_configured_with_groq() -> None:
    from app.core.config import Settings
    from app.regwatch.embed import embedder_from, relevance

    assert embedder_from(Settings(_env_file=None)) is None  # type: ignore[call-arg]
    score, reason = relevance("GAP waiver and service contract add-on disclosure for a motor vehicle", None)
    assert reason == "keyword match (no embeddings yet)" and score > 0


def test_draft_prompt_is_compact_and_skips_container_sections() -> None:
    from types import SimpleNamespace

    from app.regwatch import drafter, llm

    child_a = "(a) A dealer shall not sell an add-on product that provides no benefit to the consumer at all."
    child_b = (
        "(b) When a dealer makes a written representation about an add-on, it shall disclose it is optional."
    )
    parent = SimpleNamespace(section_ref="§1784.41", heading=None, text=f"1784.41. {child_a}\n{child_b}")
    a = SimpleNamespace(section_ref="§1784.41(a)", heading=None, text=child_a)
    b = SimpleNamespace(section_ref="§1784.41(b)", heading=None, text=child_b)
    doc = SimpleNamespace(
        citation="Cal. Civ. Code § 1784.41", title="x", external_id="CIV-1784.41", operative_on=None
    )
    template, _ = llm.prompt(drafter.DRAFT_PROMPT)
    out = drafter.render_draft_prompt(template, doc, [a, parent, b], "§1784.41(a)")  # type: ignore[arg-type]
    assert "### §1784.41(a)" in out and "### §1784.41(b)" in out and "### §1784.41\n" not in out
    assert drafter.schema_text() in out and '"title":' not in drafter.schema_text()
    assert len(drafter.schema_text()) < 11000


def test_the_check_union_is_written_once_in_the_schema() -> None:
    from app.regwatch import drafter
    from app.rules import card_schema as cs

    full = drafter._drop_titles(cs.RuleCard.model_json_schema())
    schema = json.loads(drafter.schema_text())
    assert drafter.schema_text().count('"discriminator"') == 1
    assert schema["$defs"]["Check"] == {k: full["properties"]["check"][k] for k in drafter.CHECK_KEYS}
    assert schema["properties"]["check"]["$ref"] == "#/$defs/Check"
    for name, field in (("All", "of"), ("AnyOf", "of")):
        assert schema["$defs"][name]["properties"][field]["items"] == {"$ref": "#/$defs/Check"}
    assert schema["$defs"]["Not"]["properties"]["item"]["$ref"] == "#/$defs/Check"
    assert set(schema["$defs"]) == set(full["$defs"]) | {"Check"}


def test_answer_budget_keeps_each_request_under_the_cap() -> None:
    from app.regwatch.llm import REQUEST_TOKEN_CAP, answer_budget

    # The drafting prompt: 21,950 characters were 5,891 tokens on Groq (3.7 characters a token).
    for chars in (22000, 26000):
        real = int(chars / 3.7)
        assert real + answer_budget("", "x" * chars) <= REQUEST_TOKEN_CAP - 150
    assert (
        answer_budget("", "x" * 22000) >= 1400
    )  # room for a card after a little reasoning (a card is ~1,000)
    assert 4096 <= answer_budget("", "y" * 6000) <= 6000  # test generation gets room for whole event lists
    assert answer_budget("", "z" * 40000) == 512  # never below a usable answer


def test_drafting_asks_gpt_oss_for_little_reasoning() -> None:
    from app.regwatch.llm import GroqChat, reasoning_effort

    assert reasoning_effort("openai/gpt-oss-120b") == "low"
    assert reasoning_effort("llama-3.3-70b-versatile") is None
    chat = GroqChat("openai/gpt-oss-120b", "gsk-not-a-real-key")
    assert chat._llms[0].bound.reasoning_effort == "low"  # type: ignore[attr-defined]


def test_parse_tests_fixes_a_test_deal_number_the_catalog_refuses() -> None:
    import json as _json

    from app.regwatch.drafter import parse_tests

    deal = {
        "event_type": "DEAL_CREATED",
        "occurred_at": "2026-10-01T10:00:00Z",
        "payload": {
            "dealer_id": "HM-SJ",
            "deal_number": "001",
            "channel": "showroom",
            "salesperson_ref": "SP-01",
        },
    }
    kept, dropped = parse_tests(
        _json.dumps({"tests": [{"name": "t", "expected": "fire", "given": "g", "events": [deal]}]})
    )
    assert dropped == [] and kept[0].events[0]["payload"]["deal_number"].startswith("DT-9")


def test_event_catalog_detail_states_the_limits_test_deals_must_meet() -> None:
    from app.regwatch.drafter import event_catalog_detail

    text = event_catalog_detail()
    line = next(x for x in text.splitlines() if x.startswith("- CUSTOMER_ATTACHED:"))
    assert "customer_initials" in line and "at most 3 chars" in line
    deal = next(x for x in text.splitlines() if x.startswith("- DEAL_CREATED:"))
    assert "deal_number" in deal and "pattern" in deal
    assert len(text) < 20000
