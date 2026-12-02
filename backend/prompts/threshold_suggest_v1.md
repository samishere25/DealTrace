# threshold_suggest_v1

A compliance rule in DealTrace flags deals for human review. Reviewers dismissed many of its findings, so DealTrace
tested other values of one tunable parameter on the deals they reviewed. The numbers below are final: you do not choose
the value and you do not change any number.

Write the rationale a compliance officer reads before deciding: two or three plain sentences saying what changes, what
the reviewers' decisions show, and what the trade-off is. Do not say that anything is legal or illegal, and never use
the word fraud. Return one JSON object: {"rationale": "..."}.

## Rule

{{rule}}

## Suggestion

{{suggestion}}
