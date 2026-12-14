"""The F&I conversation checker without a database.

The hero deal DT-10482 is the record every claim is checked against: GAP at $900, a service contract at $2,400,
7.900% over 72 months, $547.26 a month and $39,402.96 in total. Appearance, maintenance, tyre-and-wheel and theft
were declined, and the deal carries no 3-Day Right to Cancel notice.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.conversation import claims as extraction
from app.conversation import service
from app.conversation.checks import CLAIM_TYPES, PROFILE, Claim, check
from app.dms_sim import scenarios
from app.events import catalog
from app.events.projector import ProjectorEvent
from app.regwatch import llm
from app.rules import deal_context
from app.rules.card_schema import LAW_LABEL, POLICY_LABEL


def hero_state() -> tuple[dict[str, Any], dict[str, Any]]:
    sc = scenarios.load("dt_10482", dealer_id="0193a000-0000-7000-8000-0000000000d1")
    events = [
        ProjectorEvent(
            e.seq, e.event_type, catalog.normalise(e.event_type, e.payload), e.occurred_at, f"e{e.seq}"
        )
        for e in sc.events
    ]
    ctx, _ = deal_context.build(events)
    return ctx.state, dict(ctx.computed)


STATE, COMPUTED = hero_state()


def claim(claim_type: str, **kw: Any) -> Claim:
    kw.setdefault("speaker", "fi_manager")
    kw.setdefault("quote", "spoken words")
    return Claim(claim_type=claim_type, **kw)


def verdict(claim_type: str, **kw: Any) -> str:
    return check(claim(claim_type, **kw), STATE, COMPUTED).verdict


# --- every claim type is wired up -------------------------------------------------------------------------------


def test_every_claim_type_has_a_profile_and_a_checker() -> None:
    assert set(PROFILE) >= set(CLAIM_TYPES)
    for claim_type in CLAIM_TYPES:
        result = check(claim(claim_type), STATE, COMPUTED)
        assert result.verdict in ("contradicted", "supported", "unverifiable")
        assert result.explanation
        assert result.label in (LAW_LABEL, POLICY_LABEL)


def test_the_lane_decides_the_label_the_reviewer_reads() -> None:
    law = check(claim("addon_required", subject="GAP"), STATE, COMPUTED)
    policy = check(claim("deadline_pressure"), STATE, COMPUTED)
    assert (law.lane, law.label) == ("law", LAW_LABEL)
    assert (policy.lane, policy.label) == ("policy", POLICY_LABEL)


def test_no_check_calls_anything_fraud() -> None:
    for claim_type in CLAIM_TYPES:
        assert "fraud" not in check(claim(claim_type), STATE, COMPUTED).explanation.lower()


# --- an optional add-on sold as required ------------------------------------------------------------------------


def test_calling_an_optional_addon_required_is_contradicted_by_the_record() -> None:
    result = check(
        claim("addon_required", subject="GAP", quote="The bank requires GAP on every loan."), STATE, COMPUTED
    )
    assert result.verdict == "contradicted"
    assert result.severity == "critical"
    assert result.rule_key == "CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE"
    assert "900.00" in (result.record_value or "")


def test_an_addon_the_customer_declined_was_never_required_either() -> None:
    result = check(claim("addon_required", subject="THEFT"), STATE, COMPUTED)
    assert result.verdict == "contradicted"
    assert "declined" in (result.record_value or "")


def test_an_addon_that_is_not_on_the_deal_at_all_is_left_to_a_person() -> None:
    assert verdict("addon_required", subject="PET_INSURANCE") == "unverifiable"


# --- prices and figures said out loud ---------------------------------------------------------------------------


def test_a_charged_addon_described_as_free_is_contradicted() -> None:
    result = check(claim("addon_free", subject="VSC"), STATE, COMPUTED)
    assert result.verdict == "contradicted"
    assert "2,400.00" in (result.record_value or "")


def test_a_wrong_addon_price_is_caught_and_the_right_one_is_not() -> None:
    assert verdict("addon_price", subject="GAP", spoken_value="400") == "contradicted"
    assert verdict("addon_price", subject="GAP", spoken_value="900") == "supported"
    assert verdict("addon_price", subject="GAP", spoken_value="$900.00") == "supported"


def test_a_spoken_payment_is_allowed_to_be_rounded_but_not_wrong() -> None:
    assert verdict("monthly_payment", spoken_value="547.26") == "supported"
    assert verdict("monthly_payment", spoken_value="548") == "supported"  # within the rounding tolerance
    assert verdict("monthly_payment", spoken_value="499") == "contradicted"


def test_the_rate_and_the_term_are_compared_with_the_contract() -> None:
    assert verdict("apr", spoken_value="7.9") == "supported"
    assert verdict("apr", spoken_value="4.9") == "contradicted"
    assert verdict("term_months", spoken_value="72") == "supported"
    assert verdict("term_months", spoken_value="60") == "contradicted"


def test_the_recorded_rate_is_shown_without_trailing_zeros() -> None:
    result = check(claim("apr", spoken_value="4.9"), STATE, COMPUTED)
    assert result.record_value == "7.9%"
    assert "records 7.9%." in result.explanation


def test_the_prompt_keeps_decimal_points_in_spoken_numbers() -> None:
    # "547 dollars and 26 cents" once came back as 54726, which turned a correct statement into a contradiction.
    text = (Path(__file__).resolve().parents[2] / "prompts" / "conversation_claims_v1.md").read_text()
    assert "Never drop a decimal point" in text
    assert '"547 dollars and 26 cents" is\n  `547.26`' in text


def test_the_total_of_payments_is_the_figure_that_answers_a_total_claim() -> None:
    assert verdict("total_price", spoken_value="39402.96") == "supported"
    assert verdict("total_price", spoken_value="33000") == "contradicted"


def test_a_difference_is_reported_with_both_numbers() -> None:
    result = check(claim("monthly_payment", spoken_value="499"), STATE, COMPUTED)
    assert "499.00" in result.explanation and "547.26" in result.explanation
    assert result.evidence == {"spoken": "499", "recorded": "547.26"}


# --- what was taken off, and what cannot be undone --------------------------------------------------------------


def test_saying_an_addon_was_removed_while_it_is_still_on_the_deal_is_contradicted() -> None:
    result = check(claim("addon_declined", subject="VSC"), STATE, COMPUTED)
    assert result.verdict == "contradicted"
    assert result.severity == "critical"


def test_saying_a_declined_addon_was_removed_agrees_with_the_record() -> None:
    assert verdict("addon_declined", subject="TIRE_WHEEL") == "supported"


def test_telling_a_customer_the_deal_cannot_be_cancelled_always_reaches_a_reviewer() -> None:
    result = check(claim("no_cancellation"), STATE, COMPUTED)
    assert result.verdict == "contradicted"
    assert result.rule_key == "CA.CARS.THREE_DAY_CANCEL_NOTICE"


# --- a missing record cannot contradict anything ----------------------------------------------------------------


@pytest.mark.parametrize("claim_type", ["monthly_payment", "apr", "term_months", "total_price"])
def test_an_empty_deal_leaves_every_figure_unverifiable(claim_type: str) -> None:
    assert check(claim(claim_type, spoken_value="100"), {}, {}).verdict == "unverifiable"


def test_a_spoken_value_that_is_not_a_number_is_not_guessed_at() -> None:
    assert verdict("monthly_payment", spoken_value="about five hundred") == "unverifiable"


# --- the model extracts, it does not decide ---------------------------------------------------------------------


TRANSCRIPT = (
    "F&I: Good news, you're approved. The payment lands at 499 a month.\n"
    "Customer: And the GAP, is that something I have to take?\n"
    "F&I: The bank requires GAP on every loan, it's not optional.\n"
)


def test_claims_are_kept_only_when_their_words_are_in_the_transcript() -> None:
    reply = """{"claims": [
      {"claim_type": "monthly_payment", "speaker": "fi_manager",
       "quote": "The payment lands at 499 a month.", "subject": null, "spoken_value": "499"},
      {"claim_type": "addon_required", "speaker": "fi_manager",
       "quote": "You must buy the paint protection too.", "subject": "APPEARANCE", "spoken_value": null}
    ]}"""
    found = extraction.parse(reply, TRANSCRIPT)
    assert [c.claim_type for c in found] == ["monthly_payment"]
    assert found[0].quote_start == TRANSCRIPT.index("The payment lands")


def test_a_quote_that_was_only_rewrapped_still_counts() -> None:
    reply = '{"claims": [{"claim_type": "addon_required", "speaker": "fi_manager", "quote": "The bank requires GAP\\n  on every loan", "subject": "gap", "spoken_value": null}]}'
    found = extraction.parse(reply, TRANSCRIPT)
    assert len(found) == 1
    assert found[0].subject == "GAP"


def test_unknown_claim_types_and_unparsable_answers_are_dropped() -> None:
    assert (
        extraction.parse('{"claims": [{"claim_type": "vibes", "quote": "F&I: Good news"}]}', TRANSCRIPT) == []
    )
    assert extraction.parse("not json at all", TRANSCRIPT) == []
    assert extraction.parse('{"claims": "nope"}', TRANSCRIPT) == []
    assert extraction.parse("{}", TRANSCRIPT) == []


def test_an_unknown_speaker_is_recorded_as_unknown_rather_than_guessed() -> None:
    reply = '{"claims": [{"claim_type": "monthly_payment", "speaker": "the manager", "quote": "The payment lands at 499 a month.", "spoken_value": "499"}]}'
    assert extraction.parse(reply, TRANSCRIPT)[0].speaker == "unknown"


def test_the_prompt_tells_the_model_not_to_judge() -> None:
    template, _ = llm.prompt(extraction.PROMPT)
    assert "{{transcript}}" in template
    for word in ("fraud", "illegal", "unlawful", "violation"):
        assert word in template  # named in the sentence that forbids it
    assert "You do not decide" in template


# --- the transcript itself --------------------------------------------------------------------------------------


def test_speaker_labels_in_the_transcript_are_preferred_over_the_model() -> None:
    assert service.speaker_attribution(TRANSCRIPT) == "provided"
    assert service.speaker_attribution("just one long unlabelled stretch of talking") == "model"


def test_the_transcript_hash_changes_when_a_word_changes() -> None:
    before = service.transcript_sha(TRANSCRIPT)
    after = service.transcript_sha(TRANSCRIPT.replace("499", "549"))
    assert before != after
    assert len(before) == 64


def test_stamps_in_a_pasted_transcript_give_each_line_its_time() -> None:
    from app.conversation import timing

    text = "[00:05] Jordan: Hello.\nCustomer (1:02:15): OK.\n02:40 - Jordan: the payment is 4:15 now.\nNo stamp 3:00 here."
    segments = timing.stamped_segments(text)
    assert segments is not None and [s["start"] for s in segments] == [5.0, 3735.0, 160.0]
    assert timing.time_at(segments, text.find("payment")) == 160.0
    assert timing.time_at(segments, text.find("Hello")) == 5.0
    assert timing.stamped_segments("Jordan: no times at all.\nCustomer: none.") is None
    assert (timing.clock(135), timing.clock(3735)) == ("02:15", "1:02:15")


def test_whisper_segments_are_placed_in_the_transcript() -> None:
    from app.conversation import timing

    text = "Hello there. This warranty is required for the loan."
    raw = [
        {"start": 0, "end": 2.5, "text": " Hello there."},
        {"start": 2.5, "end": 6, "text": " This warranty is required for the loan."},
    ]
    segments = timing.whisper_segments(raw, text)
    assert segments == [
        {"start": 0.0, "end": 2.5, "char_start": 0},
        {"start": 2.5, "end": 6.0, "char_start": 13},
    ]
    assert timing.time_at(segments, text.find("required")) == 2.5
    assert timing.whisper_segments(None, text) is None and timing.time_at(None, 4) is None


def test_a_check_without_all_party_consent_is_refused() -> None:
    from app.core.errors import ValidationFailed

    with pytest.raises(ValidationFailed, match="agreed to be recorded"):
        service.require_consent(False)
    service.require_consent(True)
