# Review of the four Groq rule drafts (2026-12-03)

Prepared for the person who approves or rejects these drafts in the Regulatory inbox. All four are
still **draft**; nothing was approved or rejected. Each draft also carries this note in the audit log
(`RULE_VERSION_REVIEW_NOTE`, actor type `ai`), so the four-eyes rule is unaffected.

For every draft I checked:

- that each quote is the exact official text of the section it cites;
- that the card's logic matches what the law requires;
- that `effective_from` is right;
- that the tests cover both a firing case and a non-firing case.

All quotes were verified against the stored leginfo text. All `effective_from` dates are 2026-10-01, the CARS Act's
operative date (SB 766).

| Draft | Cites | Fixed? | Tests now | Recommendation |
|---|---|---|---|---|
| CA.CARS.ADDON_DISCLOSURE_REQUIRED | §1784.41(b) | Yes: logic and tests | 4/4 pass | **Reject**: duplicates the gold card |
| CA.CARS.TOTAL_AMOUNT_DISCL | §1784.41(c)(1), (c)(2) | Yes: logic and tests | 4/4 pass | **Reject**: duplicates the gold card |
| CA.CARS.GAP_DEFINITION | §1784.31(d), (d)(1) | No: wrong at its core | 0/4 (as drafted) | **Reject** |
| CA.CARS.AVAILABILITY_TOTAL_PRICE | §1784.40(d) | No: wrong at its core | none | **Reject** |

## CA.CARS.ADDON_DISCLOSURE_REQUIRED (§1784.41(b))

**Law.** When a dealer makes a written representation about an add-on product or service, it must disclose at least
once, in writing, that the add-on is not required.

**What was wrong:**

- The check was inverted. It fired when the disclosure *was* present.
- The check never asked whether an add-on had been represented at all.
- Its disclosure code `add_on_not_required` never occurs in the data. The catalog uses `addon_not_required`.
- The "fire" tests had no add-on at all, so the duty never arose in them.

**Fixed:**

- The check now fires when a `PRODUCT_MENU_PRESENTED` event exists and there is no `addon_not_required` disclosure
  before `CONTRACT_SIGNED`.
- `date_basis` is now `contract_signed_at`, the GVWR limit is 9,999 lbs, and exposure is the add-on total.
- The four tests were rebuilt from the draft's own test deals:
  - menu without the disclosure: fire;
  - disclosure only after signing: fire;
  - menu with the disclosure before signing: no_fire;
  - no add-on represented: no_fire.

**Recommendation: reject.** Corrected, this draft checks the same duty as the gold card
CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE, which is in review. Approving both would open two findings for one requirement
on the same deal, so keep only one of them.

## CA.CARS.TOTAL_AMOUNT_DISCL (§1784.41(c)(1), (c)(2))

**Law.** When a dealer makes a written representation about a monthly payment, it must disclose in writing the total
amount after all payments. Subdivision (c)(2) adds a duty to disclose any consideration assumed, such as a down
payment or trade-in.

**What was wrong:**

- The check was inverted. It fired when the disclosure *was* present.
- The check ignored whether a payment had been quoted.
- Its disclosure code `total_amount` never occurs in the data. The catalog uses `total_of_payments`.
- One test expected a cash deal to fire, and one expected a financed deal without the disclosure not to fire.

**Fixed:**

- The check now fires when a `FINANCE_TERMS_PROPOSED` event exists and there is no `total_of_payments` disclosure
  before `CONTRACT_SIGNED`.
- `date_basis` is now `contract_signed_at`, the GVWR limit is 9,999 lbs, severity is medium, and exposure is the
  finance charge, as on the gold card.
- The four tests are now:
  - no total disclosed: fire;
  - only the total-price disclosure given: fire;
  - total disclosed before signing: no_fire;
  - cash deal: not_applicable.

**Recommendation: reject.** Corrected, this draft checks the same duty as the gold card
CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE, which is in review. Its (c)(2) part cannot be checked from deal data. Keep only
one of the two cards.

## CA.CARS.GAP_DEFINITION (§1784.31(d))

**Recommendation: reject. The draft is wrong at its core.**

- §1784.31(d) only defines "GAP agreement". A definition creates no duty, so nothing can be a violation of it.
- The check fires on every financed deal that has GAP (APR > 0), which is the opposite of its own title.
- `inputs` contains a bogus `"0"` path, so its tests end in errors.
- Its cash-deal test can never apply, because the card's `applies_to` excludes cash deals.
- The real concern, GAP sold where it cannot pay out, is already covered by the policy card
  DT.POLICY.GAP_NO_POSSIBLE_PAYOUT.

## CA.CARS.AVAILABILITY_TOTAL_PRICE (§1784.40(d))

**Recommendation: reject. The draft is wrong at its core.**

- §1784.40 makes it a violation to *misrepresent* material information about (d) the availability of vehicles at a
  total price communicated by the dealer.
- The card only checks that a price was quoted before signing, which is not the prohibited conduct.
- Checking availability at an advertised price needs advertising and inventory data, which deal events do not carry.
- The draft has no test deals.

## How the fixes were stored

Each fix was saved the way an editor's change is saved: the definition was changed while in draft, and the test deals
were replaced. The validation runs `schema` and `unit_tests` were recorded as passed.

Neither draft was put through the full validation chain, because that chain moves a passing draft to in_review
automatically, and these drafts are to stay in draft. The audit chain verified after the change (460 entries, 2,050
deal chains).
