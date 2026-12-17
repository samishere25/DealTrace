# Severity rubric for rule cards

Adopted December 17, 2026. This rubric explains how a rule card's severity is chosen. It was written after the 17
current cards were created: their severities were set when the cards were first written, without a written rubric.
The table below checks each card against this rubric. This document changes no card; a card flagged here keeps its
current severity until the compliance team decides to change it.

## Levels

| Severity | Use it when |
|---|---|
| **High** | The customer paid for something with no benefit, lost a legal right, or was charged after they had already agreed (no consent). |
| **Medium** | Required information was missing, or the product's benefit is low or based on our own estimate. |
| **Low** | A paperwork or record gap with no proven money harm. |
| **Critical** | Reserved for the most serious cases. No current rule uses it. |

When a card could fit two levels, pick the higher one only if the rule's check proves the harm. If the harm depends on
an estimate (for example a benefit simulation), use Medium.

## Where severity lives

- Each card's severity is in its JSON file: `backend/data/gold/<RULE_ID>.json` (law) and
  `backend/data/policy_cards/<RULE_ID>.json` (internal policy). The allowed values (`low`, `medium`, `high`,
  `critical`) are defined in `backend/app/rules/card_schema.py`.
- A finding copies the severity of the card that raised it. In the priority score, severity counts for 45%
  (`backend/data/scoring.yaml`: low 1, medium 2, high 3, critical 4 points).
- The synthetic data's expected answers repeat the same values in `backend/app/dms_sim/issues.py` (`SEVERITY`). If a
  card's severity changes, change it there too.
- RegWatch drafts: the AI proposes a severity from the four allowed values, with no rubric in its prompt. Reviewers
  should check it against this rubric before approving.

## The 17 current cards

| # | Rule ID | Lane | Current severity | Reason under this rubric | Fits? |
|---|---|---|---|---|---|
| 1 | CA.CARS.ADDON_NOT_REQUIRED_DISCLOSURE | Law | Medium | The required "this add-on is not required" disclosure is missing. | Yes |
| 2 | CA.CARS.CAT_MARKING_NO_CONVERTER | Law | High | Catalytic converter marking sold for a vehicle with no converter: paid for something with no benefit. | Yes |
| 3 | CA.CARS.EV_OIL_CHANGE | Law | High | Oil-change plan sold on an electric vehicle: paid for something with no benefit. | Yes |
| 4 | CA.CARS.LOWER_PAYMENT_WARNING | Law | Medium | The required warning that a lower payment can cost more in total is missing. | Yes |
| 5 | CA.CARS.NITROGEN_LOW_PURITY | Law | High | Nitrogen fill below the required purity: the customer did not get what was sold. | **Flag: borderline.** The tires are still filled, so the benefit is reduced rather than none, which reads as Medium. |
| 6 | CA.CARS.PAINT_PROTECTION_VOIDS_WARRANTY | Law | High | The product voids the manufacturer's paint warranty: the customer loses a right they had. | Yes |
| 7 | CA.CARS.THREE_DAY_CANCEL_NOTICE | Law | High | The 3-day cancellation document was not given: in practice the customer loses the legal right to cancel. | Yes (also missing information; High because the right itself is lost) |
| 8 | CA.CARS.TOTAL_OF_PAYMENTS_DISCLOSURE | Law | Medium | The payment was shown without the required total of payments. | Yes |
| 9 | CA.CARS.VSC_VOID_PREEXISTING | Law | High | The service contract excludes the conditions this vehicle already has (crash, flood, mechanical), so it does not cover the likely repairs. | Yes, on the view that the exclusion removes most of the benefit |
| 10 | DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED | Policy | High | A product was added after the customer accepted the terms, or without consent. | Yes |
| 11 | DT.POLICY.DUPLICATE_COVERAGE | Policy | Medium | Two products of the same type on one deal. | **Flag: does not fit.** The second product adds no benefit, which this rubric calls High. Medium holds only if the two products' coverage differs. |
| 12 | DT.POLICY.FEE_AFTER_PRICE_ACCEPTED | Policy | High | A fee was added after the customer accepted the price. | Yes |
| 13 | DT.POLICY.GAP_NO_POSSIBLE_PAYOUT | Policy | Medium | GAP whose payout is zero according to our benefit simulation: the benefit is based on our estimate. | Yes (the spec's example card used High; under this rubric Medium is right because it rests on a simulation) |
| 14 | DT.POLICY.PAYMENT_MASKING | Policy | Medium | The term was extended after acceptance, with products added, so the payment barely moved while the total rose by more than $3,000. | **Flag: does not fit.** The customer is charged more after they agreed, which this rubric calls High. |
| 15 | DT.POLICY.RATE_CHANGE_NO_REASON | Policy | Low | A rate or term change with no reason code: a record gap, no proven money harm. | Yes |
| 16 | DT.POLICY.RATE_UP_AFTER_APPROVAL | Policy | High | The APR was raised after the customer accepted the terms. | Yes |
| 17 | DT.POLICY.VSC_WARRANTY_OVERLAP | Policy | Medium | The service contract runs 24 months or more inside the factory warranty: low benefit for that period. | Yes |

## Summary

- 14 of 17 cards fit the rubric.
- 2 do not fit: DT.POLICY.DUPLICATE_COVERAGE and DT.POLICY.PAYMENT_MASKING. The rubric points to High for both;
  they are Medium today.
- 1 is borderline: CA.CARS.NITROGEN_LOW_PURITY is High; reduced benefit would point to Medium.
- Changing any of these is a rule change: it needs a new rule version, review and approval, and the matching update
  in `backend/app/dms_sim/issues.py`.
