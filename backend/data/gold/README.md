# Gold rule cards v1 (DealTrace)

These 9 cards are the gold set (the GAP card moved to the policy lane on 2026-12-02) for the California CARS Act (Civ. Code Title 1.5B). They are used in two ways:

1. As the first real rule versions (loaded with `dealtrace rules load-gold`, origin `gold`).
2. As the answer key that AI-drafted rule cards are scored against (`eval/draft_vs_gold.py`).

**Status: drafted from the statute text, then reviewed.** Each card's quotes are checked word for word against the official text, and every card was approved in the app by someone other than the person who loaded it.

## File format

Each file is `{ "card": …, "tests": …, "review": … }`.

- `card` follows `rulecard-v1` (backend spec section 9). This is the only part loaded as a rule version.
- `tests` are plain-language test intents. Each one is turned into an event-list fixture for `rule_tests` (at least the ones marked `fire` and `no_fire`).
- `review` holds the verification status, the legal basis, open questions and the data each card needs. It is never loaded into the rule itself.

If the loader's recomputed `inputs` differ from the file, regenerate `inputs` from `check`. Never change the check logic to make the loader pass. If an `exposure` or evidence path does not exist in deal state yet (for example `state.products_total`), add it to the projector; do not change the card.

## How to verify one card (both verifiers)

1. Open the official section on leginfo. The URL pattern is
   `https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=CIV&sectionNum=1784.42`
   (change the section number).
2. Compare every `quote` with the official text, word for word. Where the quote says `<<PASTE …>>`, copy the exact official subdivision text in.
3. Read the `check` in plain words and confirm it matches what the text requires. Look at the tests: would each expected result be right?
4. Answer any `review.review_question`.
5. Add your name to `review.verified_by` and the date to `review.verified_on`. When both people have signed, set `review.status` to `verified`.

The quote verifier rejects any card that still contains a `<<PASTE …>>` placeholder, so unverified cards cannot go live by accident.

## Checklist

| Card | Section | Quote | Interpretive? | Verifier 1 | Verifier 2 |
| --- | --- | --- | --- | --- | --- |
| CA.CARS.EV_OIL_CHANGE | §1784.42(a)(5) | Filled, check against leginfo | No | | |
| CA.CARS.CAT_MARKING_NO_CONVERTER | §1784.42(a)(6) | Filled, check against leginfo | No | | |
| CA.CARS.NITROGEN_LOW_PURITY | §1784.42(a)(1) | Filled, check against leginfo | No | | |
| CA.CARS.PAINT_PROTECTION_VOIDS_WARRANTY | §1784.42(a)(7) | Filled, check against leginfo | No | | |
| CA.CARS.VSC_VOID_PREEXISTING | §1784.42(a)(4) | Filled, check against leginfo | Yes (uses a proxy) | | |
| ~~CA.CARS.GAP_NO_POSSIBLE_PAYOUT~~ | moved | Now DT.POLICY.GAP_NO_POSSIBLE_PAYOUT in data/policy_cards (team decision 2026-12-02; §1784.42(a), (c) are context only) | | | |
| CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE | §1784.41(b) | Pasted 2026-12-03 from the official leginfo text (review.quote_sources); verify | No | | |
| CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE | §1784.41(c)(1) | Pasted 2026-12-03 from the official leginfo text (review.quote_sources); verify | No | | |
| CA.CARS.LOWER_PAYMENT_WARNING | §1784.41(d) | Pasted 2026-12-03 from the official leginfo text (review.quote_sources); verify | No | | |
| CA.CARS.THREE_DAY_CANCEL_NOTICE | §1784.43(a)(1)(A), (b) | Pasted 2026-12-03 from the official leginfo text (review.quote_sources); verify ((b): its first sentence) | Yes (which price; answered 2026-12-02) | | |

## Scope

Every card uses `gvwr_lbs_max: 9999`, because §1784.31 excludes vehicles with a gross vehicle weight rating of 10,000 pounds or more. Wholesale, fleet and commercial-purchaser sales are also excluded by §1784.31; the dataset has none of these.

## Data the dataset must add

- `VEHICLE_SELECTED`: `fuel_type` (gas, hybrid, ev, diesel), `has_catalytic_converter` (false only for EVs), `history` {`prior_crash`, `prior_flood`, `prior_mechanical_issue`} (used vehicles only).
- `PRODUCT_ADDED.coverage` by product type:
  - MAINTENANCE: `oil_changes`
  - THEFT: `vin_etching`, `catalytic_converter_marking`
  - TIRE_WHEEL: `nitrogen_fill`, `nitrogen_purity_pct`
  - APPEARANCE: `voids_paint_warranty`
  - VSC: `excludes_preexisting`
- `PRODUCT_MENU_PRESENTED.compares_lower_payment`.
- `DISCLOSURE_PRESENTED.disclosure_type` values: `total_price`, `addon_not_required`, `total_of_payments`, `lower_payment_warning`.
- `DOCUMENT_ATTACHED.doc_type` value: `three_day_cancel_notice`.

## Not in this gold set, and why

| Item | Reason |
| --- | --- |
| §1784.42(a)(3), GAP not compliant with §2982, §2982.2 or §2982.12 | Needs those sections read first; make it card 11 afterwards |
| §1784.43(d), refund within 48 hours | The check library has no "within N hours" operation. A useful demo of `needs_new_check` |
| §1784.44, recordkeeping | Mostly not checkable from deal events |
| §1784.40, misrepresentation | About what was said, which deal data cannot show |
| Existing detectors: late add-on / no consent, fee after acceptance, rate after approval, missing reason code, duplicate coverage, VSC warranty overlap | No CARS Act section confirmed yet. Keep them as policy checks (see the policy lane) unless the team finds a section |
| Price outlier | An ML signal, not a rule |
