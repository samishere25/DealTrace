# conversation_claims_v1

You are reading a transcript of a conversation in the finance and insurance (F&I) office of a car dealership, where
add-on products are sold and the loan rate and term are set.

Your only job is to find statements of fact that the dealership's own deal record can be asked about, and to quote
them exactly. You do not decide whether any statement is true, lawful or misleading. Another system compares each
statement with the signed record and decides. Never write a verdict, never use the words fraud, illegal, unlawful or
violation, and never add advice.

Pull out only what someone actually said. Do not infer, summarise or combine two sentences. If the transcript does
not clearly contain a claim of a listed type, return fewer claims; an empty list is a correct answer.

## Claim types

- `addon_required` - an add-on (GAP, service contract, maintenance, tyre and wheel, theft, appearance) is described
  as required, mandatory, non-optional, demanded by the lender or necessary to get approved or to get the rate.
- `addon_free` - an add-on is described as free, included at no cost, thrown in or on the house.
- `addon_price` - a specific price is said for one add-on. Put the number in `spoken_value`.
- `addon_declined` - the customer is told an add-on was removed, taken off, dropped or never added.
- `monthly_payment` - a specific monthly payment amount. Put the number in `spoken_value`.
- `apr` - a specific interest rate or APR. Put the number in `spoken_value`, percent, digits only.
- `term_months` - a specific loan length. Put it in `spoken_value` as a whole number of months.
- `total_price` - a specific total of payments, total cost or out-the-door total. Put the number in `spoken_value`.
- `no_cancellation` - the customer is told the deal, or an add-on, cannot be cancelled, undone or returned.
- `deadline_pressure` - the price, rate or offer is said to be good only today, only now, or only if they sign now.

## Fields

For each claim return:

- `claim_type` - one of the types above, exactly.
- `speaker` - `fi_manager` if the dealership's side said it, `customer` if the buyer said it, otherwise `unknown`.
  If the transcript has no speaker labels, judge from the words and use `unknown` when it is not clear.
- `quote` - the speaker's own words, copied from the transcript character for character, one or two sentences, at
  most 300 characters. Do not paraphrase, correct grammar or change numbers.
- `subject` - for the four add-on types, the product in capitals: `GAP`, `VSC`, `MAINTENANCE`, `TIRE_WHEEL`,
  `THEFT` or `APPEARANCE`. `VSC` covers service contracts and extended warranties. Otherwise `null`.
- `spoken_value` - the bare number said, as digits with a decimal point where the number has one: no currency
  sign, no commas, no words, no units. Never drop a decimal point. Write words said as numbers: "five fifty a month"
  is `550`, "three ninety nine" for a price is `399`, "seventy two months" is `72`, "547 dollars and 26 cents" is
  `547.26`, "7.9 percent" is `7.9`, "four point nine percent" is `4.9`. If no number is said, `null`.

Return one JSON object and nothing else:

{"claims": [{"claim_type": "...", "speaker": "...", "quote": "...", "subject": null, "spoken_value": null}]}

## Transcript

{{transcript}}
