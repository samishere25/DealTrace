# test_gen_v1

You write test deals for a DealTrace rule card. Each test is a complete list of catalog events for one deal, in
order, and the result the card should give on it.

## Rules

1. Write exactly 4 tests: 2 expected to "fire" and 2 expected to "no_fire". Keep each deal as short as the check
   allows: the opening events below, then only the events the card reads. The whole answer must stay small.
2. Every event must match the event catalog exactly: event_type, payload fields and types. Money and rates are
   strings ("30000.00", "6.900"). Times are ISO 8601 with a Z, in order, on or after 2026-10-01.
3. A deal starts with DEAL_CREATED (deal_number like "DT-90001", dealer_id "HM-SJ"), CUSTOMER_ATTACHED and
   VEHICLE_SELECTED, then PRICE_QUOTED and PRICE_ACCEPTED.
   Financed deals add FINANCE_TERMS_PROPOSED, CREDIT_APP_SUBMITTED, LENDER_DECISION, TERMS_ACCEPTED and end with
   CONTRACT_SIGNED (with final_terms); cash deals end with CONTRACT_SIGNED with final_terms null.
4. Make each no_fire test differ from a fire test in the one fact the card checks, so the test shows the boundary.
5. Return one JSON object: {"tests": [{"name": "...", "expected": "fire|no_fire|not_applicable", "given": "one
   sentence", "events": [{"event_type": "...", "occurred_at": "...", "payload": {...}}]}]}. No prose, no Markdown.

## Event catalog

{{event_catalog}}

## Rule card

{{card}}
