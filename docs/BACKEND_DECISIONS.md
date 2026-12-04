# Backend decisions where the spec was silent or the world changed

Each entry says what the spec says, what was built, and why. Change any of these by editing the code and
this file together.

## Phase 0

| Topic | Spec | Built | Why |
|---|---|---|---|
| MinIO image | `minio/minio`, `minio/mc` | `cgr.dev/chainguard/minio` for both `minio` and `minio-init` | Official MinIO images are no longer published on Docker Hub or quay.io. Chainguard rebuilds MinIO from source and ships `mc` and `bash` in the same image. |
| SQLAlchemy version | "SQLAlchemy 2.0" | pinned `>=2.0.36,<2.1` | OpenTelemetry's SQLAlchemy instrumentation does not support 2.1, so database spans would be missing. |
| XGBoost package | XGBoost | `xgboost-cpu` | Official CPU-only wheel with the same `xgboost` import; avoids a ~200 MB GPU dependency. |
| Roles script | `initdb/00-roles.sql` (section 4) vs `00-roles.sh` (phase 0 prompt) | `backend/initdb/00-roles.sh` | Passwords come from environment variables, which a `.sql` init file cannot read. |
| Extensions | Created by phase 1's first migration | Also created by `00-roles.sh` as superuser | `vector` needs superuser; the migration repeats them with `IF NOT EXISTS`. |
| Unhandled errors | Error codes list has no 500 | `internal_error` (HTTP 500) with a generic message | Every response keeps the `{error: {code, message}}` shape. |

## Phase 1

| Topic | Spec | Built | Why |
|---|---|---|---|
| `user_roles` primary key | No PK listed | `id uuid PRIMARY KEY`; `UNIQUE NULLS NOT DISTINCT (user_id, role, dealer_id)` | The ORM needs a key; `dealer_id` is nullable so it cannot be part of a PK. NULLS NOT DISTINCT keeps one group-wide grant per role. |
| `fi_manager` scope | "always dealer-scoped" | CHECK `role <> 'fi_manager' OR dealer_id IS NOT NULL` | Enforced in the database. |
| `created_at` columns | Not listed on `watchlist_items`, `threshold_suggestions`, `rule_retirement_proposals`, `ai_draft_runs`, `event_hash_checkpoints` | Added, `DEFAULT now()` | `v_regulatory_inbox` must be newest first; checkpoints and model calls need a time. |
| RLS policy expression | `dealer_group_id = current_setting('app.dealer_group_id')::uuid` | `dealer_group_id = dealtrace_current_group()`, which is `NULLIF(current_setting('app.dealer_group_id', true), '')::uuid` | With no tenant set, queries return no rows instead of raising an error. Still fails closed. |
| Tenant tables | "carry dealer_group_id NOT NULL" | RLS on the 17 tables with `dealer_group_id NOT NULL`, plus `assistant_messages` through its thread | `users` (spec: no RLS), `outbox` and `audit_log` (nullable, global rows) and `dealer_groups` (the tenant registry, needed by per-group workers) have no RLS. |
| `api_clients` lookup | RLS, but ingestion finds the client by key before the tenant is known | RLS as specified | Phase 2 needs a narrow `SECURITY DEFINER` lookup by `key_hash` (or the owner role) for the X-API-Key dependency. |
| "Open-like" findings | Partial UNIQUE (deal_id, rule_id) "where status is open-like" | `open`, `in_review`, `confirmed`, `escalated` | Statuses in which the finding is still live; a new fire must not open a second one. |
| Append-only TRUNCATE | Statement trigger | Trigger on all four tables | For `deal_events` a plain `TRUNCATE` is refused first by the foreign key from `deal_versions`; with `CASCADE` the trigger refuses it. |
| `findings.public_id` | `F-` + a sequence | `DEFAULT 'F-' || nextval('finding_public_id_seq')`, sequence starts at 1 | Phase 7 sets the sequence start if the hero findings must be F-2291 to F-2294. |
| Assistant read grants | "SELECT on read models, rules, citations and sections" | dealer_groups, dealers, deals, deal_events, deal_versions, deal_current, evaluations, findings, rules, rule_versions, rule_citations, legal_sources, legal_documents, document_versions, document_sections, product_price_scores | Exactly the data the nine tools in 12.4 read. No users, refresh_tokens, api_clients, audit_log or injected_issues. |
| `dealtrace_eval` grants | SELECT injected_issues, findings, evaluations; INSERT eval_runs | Exactly that | Phase 9 may need `rules` (to map rule keys); revisit then. |
| Downgrade of 0001 | — | Keeps the extensions | They belong to the superuser that created them in `00-roles.sh`. |

## Phase 2

| Topic | Spec | Built | Why |
|---|---|---|---|
| `dealers.city` | Not in the `dealers` table | Migration 0012 adds `city text` | `frontend/src/types` `Dealer` has `city`, and spec 13 requires responses to match those types. |
| API-key lookup under RLS | `api_clients` has RLS | `dealtrace_api_client_by_key(hash)`, `SECURITY DEFINER`, EXECUTE granted only to `dealtrace_app` | The key must be checked before the tenant is known; the function returns only the matching row. |
| Roles at request time | Access JWT carries sub, dealer_group_id, roles | Claims are issued as specified, but every request reloads the user and roles from the database | A revoked role or deactivated account takes effect immediately, not after 15 minutes. |
| Refresh reuse | "Rotated on every use" | Reusing a revoked refresh token revokes every live token of that user | Standard theft detection for rotating refresh tokens. |
| Refresh cookie | httpOnly, SameSite=Strict | Name `dt_refresh`, path `/api/v1/auth`, `Secure` except when `APP_ENV` is `local` or `test` | Browsers accept it over plain http on localhost during development. |
| Lockout response | "locks for 15 minutes" | 429 `rate_limited` with a clear message | Fits the spec's error codes; the IP limit and the account lock both answer 429. |
| Lockout keys | Redis | Counters keyed by a SHA-256 prefix of the lower-cased email | Emails never sit in Redis. |
| `User.role` in `/me` | Frontend shows one title | Highest of admin > compliance officer > legal reviewer > auditor > F&I manager, plus a `roles` list | The frontend type has a single `role` string; `roles` gives the full set. |
| Notes on findings (13.3) | Row shows two marks | Compliance officer everywhere, F&I manager for own dealers | Spec 8.3: "An F&I manager can add notes and documents ... An auditor can only read." |

## Phase 3

| Topic | Spec | Built | Why |
|---|---|---|---|
| Material version (`version_no`) | Increases only on events that change price, products, fees, rate, term or down payment | Version 0 while quoting; PRICE_ACCEPTED opens v1 and the first finance terms complete it; later, a change opens a new version unless the previous material change was of the same kind | Reproduces the frontend's hero versions exactly (v1 566.40, v2 GAP + service contract 633.15, v3 term 72 547.26): two products added from one menu are one version. |
| Sales tax base | "Tax uses the dealer's synthetic rate" | Vehicle price x rate; fees and products untaxed | Matches the dataset generator (README note 3). Fee taxability is not confirmed with CDTFA. |
| Tax rate source | calibration.yaml (phase 4) | `append(..., tax_rate_for_dealer=...)`, default 0; the rate is stored in the deal's first state | A rebuild never depends on today's configuration. Phase 4 wires calibration.yaml in. |
| Advisory lock key | `hashtextextended(deal_id::text, 0)` | `hashtextextended('<dealer_group_id>:<deal_number>', 0)` | DEAL_CREATED must be serialised before the deal row (and its id) exists. Same effect: one writer per deal. |
| `total_price` in deal_current | Listed, not defined | vehicle price + fees + sales tax + products | The customer's cash price before down payment and trade. |
| Catalog details not in 5.3 | — | `VEHICLE_SELECTED.book_value` (10.1 says it lives there); `PRODUCT_ADDED.coverage` = {max_benefit, deductible, description}; `consent` optional (planted no-consent cases); `CONTRACT_SIGNED.final_terms` optional for cash deals; `PRODUCT_MENU_PRESENTED.payment_options` = [{term_months, monthly_payment, apr}] | Every field typed, so no free-form numbers (floats) can enter a hash. |
| Money and rate input | Strings with 2 and 3 decimals | Strings or integers accepted; JSON numbers with a fraction refused; more decimals than allowed refused | Floats never reach a hash; integers are exact. |
| Merkle details | Leaves sorted by deal_id; odd leaf paired with itself | Empty group = genesis hash; one leaf = that leaf; first checkpoint chains from the genesis hash | Edge cases the spec leaves open. |
| Hash test vectors (phase 3) | Five vectors | `tests/fixtures/hash_vectors.json`, generated independently with `json.dumps(sort_keys=True)` on ASCII data | For such data that equals RFC 8785, so the vectors check our implementation against a second one. |

## Phase 4

| Topic | Spec | Built | Why |
|---|---|---|---|
| Generator | Port dealtrace_synthetic/dms_sim, emit exact catalog shapes, no adapter | Ported to `backend/app/dms_sim/`; only `render()` (event payloads) and the hero builder changed; the planning, calibration, issues and validation code is unchanged | The answer key, calibration and self-test stay exactly as validated. Ported modules are excluded from ruff and mypy strict; `tests/unit/test_dms_sim.py` covers their output. |
| Product codes | product_type in GAP, VSC, MAINTENANCE, TIRE_WHEEL, THEFT, APPEARANCE | The catalog keeps `product_code` (PAINT_FABRIC, PREPAID_MAINT, THEFT_ETCH ...) and events carry the spec `product_type` | `product_catalog.csv` already has both columns; codes identify a catalog row, types are what rules read. |
| actor_type | user, system, dms, ai | Every simulator event is `dms`; `actor_id` keeps SP-05, FM-02, CUSTOMER, the lender ref or SYSTEM | The simulator is a DMS integration posting through `POST /ingest/events`. |
| customer_initials | At most 3 characters | Events carry `MA`; the flat exports keep the dataset's `M.A.` | The database CHECK is `char_length <= 3`; the export validator expects the dotted form. |
| Hero deal | `data/scenarios/dt_10482.yaml` | YAML in catalog shapes; the seed swaps the rooftop code for the dealer's id; the batch builder reads the same file | One source for the hero deal in the seed, the exports and the tests. |
| Dates | 2026-09-01 to 2026-11-30 | `calibration.yaml` and `reference.py`; validator note updated | SYNTHETIC_DATA_SPEC 2. |
| Exports | data/exports/<batch>/ | `dealtrace sim export --batch synthetic_v1|synthetic_v1_holdout`; output is git-ignored | Derived files (about 25 MB); regenerate any time, byte-identical for a seed. |
| Ingestion | Up to 100 events per call | Each event in its own transaction; per-event `created`, `duplicate` or `error`, plus `deal_id` | One bad event never rolls back the others; the seed needs deal ids to write the answer key through `dealtrace_sim`, which cannot read deals. |
| Seed speed | Under 10 minutes | Six parallel HTTP lanes split by deal; each deal's events stay in order | The per-deal advisory lock keeps chains correct under parallel posting. |
| Frontend mapping | Response shapes match frontend/src/types | `app/events/schemas.py` maps product types (APPEARANCE -> PAINT_FABRIC ...), event names (PRICE_ACCEPTED -> PRICE_AGREED, approved LENDER_DECISION -> CREDIT_APPROVED ...) and deal status labels; events without a frontend name keep their catalog name, with `event_type` and `payload` added | The only place where the two vocabularies meet. Phase 11 regenerates the frontend types from OpenAPI. |
| Deal ids in the API | Public ids | `id` is the deal number (DT-10482); dealers and users keep UUIDs | Spec 13 names deal_number, public_id and rule_key as public ids. |
| customer_exposure | DATA.md: 39,402.96 - 33,984.00 | Final total of payments minus the first agreed version's total, floored at 0 | Matches the hero number exactly. refund_exposure is the sum of open findings' exposure (0 until phase 7). |
| Deal status label | 'In review', 'Ready to fund', 'Funded', 'On hold' | cancelled/unwound -> On hold; open findings -> In review; contracted -> Ready to fund; else In review; Funded never (no funding events in v1) | The frontend vocabulary from the projection plus findings. |
| Synthetic jobs | Celery job with progress in job_runs | `job_runs.stats` holds params, progress, stage, result and the caller's dealer group; the worker posts to `http://api:8000` | job_runs has no tenant column. |

## Phase 5

| Topic | Spec | Built | Why |
|---|---|---|---|
| Sections with two texts | Not covered | Civ. Code §2982, §2985.8 and Veh. Code §11709.2 are stored as two documents each: `<id>@until-2026-10-01` (operative, then repealed on 2026-10-01) and `<id>@from-2026-10-01` (operative) | User decision 2026-12-01. SB 766 amended these sections and also repealed-and-added them; leginfo lists both texts. The old text itself says "shall remain in effect only until October 1, 2026". Deals before Oct 1 are judged by the old text. |
| Reaching those texts | Section display pages | leginfo's version list is a JSF page; each version is opened with the same form post a browser makes, on a fresh session, at most one request every 2 seconds | A second choice on the same session is refused (403). |
| Withdrawal matching | Same RIN and a withdrawal statement | Same RIN, or the same CFR part, and a withdrawal statement | FR 2026-02866 withdraws the CARS Rule (16 CFR 463, RIN 3084-AB72) but lists only RINs 3084-AB60 and 3084-AB74. The CFR part is in the Federal Register's own data. |
| FTC CARS Rule in the seed | Starts as vacated | FR 2023-27997 loads as published (2024-01-04), then vacated on 2025-01-27, entered as a person's change with the rule's own stored text as evidence; FR 2026-02866 then withdraws it on 2026-02-12 | Court decisions are entered by a person (spec 8.2); no court document is stored in v1. |
| In-force date of long-standing sections | Not given | Taken from the section's history note: an explicit "Effective <date>", otherwise January 1 after the statute year (Cal. Const. art. IV §8(c)); §2982.12 is in force from 2025-01-01 | Using the retrieval date would have made GAP rules inapplicable to October and November deals. |
| CARS Act sections | §§1784.20-1784.44 | Fetched every number; 12 exist (1784.20-23, .28, .30-31, .40-44), exactly the DMV manual's list; all operative from 2026-10-01, enacted by SB 766 (effective 2026-01-01) | Numbers in between do not exist on leginfo. |
| SB 766 bill document | Chaptered bill | The bill page's visible text is short (the full text loads separately); it is kept as the `enacted_by` reference only | Rule cards cite the codified sections, never the bill. |
| HTML parser | selectolax | selectolax's lexbor backend | The default (Modest) backend is removed in selectolax 1.0. |
| History notes | — | Kept in the section text ("(Amended by Stats. ...)"), excluded from subdivision spans | They date the text, and quotes never run into them. |
| Embeddings | mistral-embed in batches of 32 | Skipped with a warning when MISTRAL_API_KEY is missing; `dealtrace regwatch embed` fills them later; watchlist relevance falls back to a keyword score | Spec 15 phase 5 step 2. |
| Routers | Routers call services; only repositories touch the database | RegWatch's read endpoints query in the router module | Kept small for now; moving them to `regwatch/repository.py` is listed for phase 11 hardening. |

## Phase 6

| Topic | Spec | Built | Why |
|---|---|---|---|
| Gold-card data | Catalog 5.3 | VEHICLE_SELECTED gains fuel_type, has_catalytic_converter and history; Coverage gains the product flags the gold cards read; PRODUCT_MENU_PRESENTED gains compares_lower_payment; the projector mirrors apr, term_months, down_payment, products_total, fees_total and total_price at the top of the state | The gold cards read these paths (state.products_total and others). Listed in BACKEND_SPEC 5.3 "Catalog additions". |
| Hero deal | 22 events | 25 events: three clean disclosures (total price, add-ons not required, total of payments); no lower-payment warning, because its menu compares a lower payment | The hero is the payment-masking case; the law card CA.CARS.LOWER_PAYMENT_WARNING and the policy check both fire (user decision "Both"). |
| Absent and missing | true / false / unknown | A product that is not on the deal makes a condition about it false (pass); a product that is there but lacks the field gives unknown (insufficient_data) | A rule about GAP must pass on a deal without GAP, and must not guess when the GAP's data is missing. |
| changed_after | Changed after an event | Compared with the value at the anchor event, or with the first value set after it if it was not set yet; changes at or after CONTRACT_SIGNED are ignored | Finance terms arrive after PRICE_ACCEPTED; setting a value for the first time is not a change. |
| Annual mileage | From calibration | 12,000 miles a year | The common lease and warranty estimate; gives the hero's 36-month overlap (DATA.md). |
| Warranty left | Not given | A new vehicle has the full warranty (it starts at delivery); a used one loses the months since in-service and the miles on the odometer | The catalog has months, miles and in-service date. |
| Depreciation | By condition and age from calibration | By make, model and trim from vehicle_catalog.csv (the generator's own rates); default 23% then 12.5% a year | The same rates that made the synthetic deals, so the simulation and the answer key agree. |
| Transaction type | retail_installment, lease, cash | Cash when no APR was agreed or the signed contract has no finance terms; the catalog has no lease events | Derived from the events. |
| Benefit verdicts | Simulators | Frontend bands kept (GAP by loan-to-value 0.9 and 0.8, VSC by warranty overlap 0 and 0.6); a simulated GAP payout of $0 always gives "Little or no benefit" | The UI reads the same as the prototype, and the simulator still decides the no-payout case. |
| Semantic diff | DeepDiff | Plain comparison of the fields that move money (price, fees by code, products by id, APR, term, down payment) | Same result with less path parsing; each change gets its event and its monthly and total effect. |
| Diff and graph endpoints | ?from&to, ?version | `diff?from&to` (default 1 and latest) also returns `semantic_changes`; `dependency-graph?from&version` | The frontend compares any two versions. |
| Scheduling a new version | Older version gets effective_to on activation | It gets effective_to = the new effective_from when the new version is scheduled, and becomes superseded on activation | The database forbids overlapping in-force ranges, and scheduled already counts. |
| Auto-rejection | AI draft failing schema or quotes | Only `ai_draft` versions are rejected automatically; gold and human drafts with a failing quote stay in draft | User instruction: a gold card with a <<PASTE>> quote stays in draft. |
| Activation gate for policy rules | operative or effective | The internal policy's `adopted` status also counts as in force | Policy-lane rules cite DEALTRACE_POLICY_v1 (commit 3/3). |
| VSC start month | Not in the catalog | `Coverage.starts_after_months`; the generator writes `remaining warranty - vsc_overlap` for every service contract and both batches are regenerated | User decision 2026-12-02. Without it every new-car VSC looked like a 36-month overlap and the policy check would fire on most of them. |
| Missing reason code | RATE_CHANGED only (10.4) | Rate or term changes without a reason; planted masking and rate-after-approval deals carry `secondary` labels for it (and masking for DT.POLICY.PAYMENT_MASKING) | User decision 2026-12-02: gives the hero its F-2294; the eval counts expected secondaries, not false positives. |
| Payment masking (policy) | Term increase + products + thresholds | Exactly that, whatever the reason code; a term change with no products added is not masking | User decision 2026-12-02: a reason must not switch the check off, or a dealer could avoid it by typing one. A present reason lowers the confidence factor in the phase 7 priority score and is shown in the evidence. Restructured deals that match by chance stay as realistic false positives (45 and 21 in the benchmark); the answer key is not changed to hide them. |
| Heavy-duty planted issues | Not covered | Labelled `not_applicable` (secondaries follow) | Spec: any issue on a vehicle of 10,000 lbs or more is out of scope. |
| Data-entry noise | Expected `fire` | Expected `no_fire` | The correction comes before TERMS_ACCEPTED with a reason code; rate_after_approval only looks after acceptance (10.4). |
| Miles to months | Annual mileage | Rounded half up | 35,950 delivery-adjusted miles still count as 36 months. |
| Selectors | `where` on payload keys | Dotted keys (`consent.method`); a missing key matches null | The late add-on policy needs verbal-only consent. |
| v1 comparisons | Not in 9.2 | `computed.v1_monthly_payment`, `v1_total_of_payments`, `total_of_payments_change_since_v1` | The masking thresholds compare with the first agreed version, as the generator's planting does. |
| New vehicle history | History on used vehicles only | The projector records a new vehicle's history as all false | Otherwise the VSC card reports insufficient_data on every new car. |
| Gold card reviewers | gold_rule_cards needs authored_by and reviewed_by | authored_by is the person running `rules load-gold --by`; reviewed_by stays empty until two team members verify the card (migration 0014) | Nobody has verified the cards yet; the loader must not invent a reviewer. |
| Validation for gold loads | Full chain in phase 8 | The loader records schema, quotes, unit tests, an impact replay on every stored deal (rule_impact_results) and a conflict check for duplicate checks and shared inputs | The state machine needs all of them for in_review; the NetworkX graph, threshold overlaps and contradictions come with the phase 8 chain. |
| Policy document | docs/policies | Same file in backend/data/policies (a unit test keeps them identical), stored through regwatch ingest with sections `§1`-`§7` | The API image carries backend/ only. |
| Section refs | — | Stored and cited in the same form (`§1784.42(a)(5)`, `§3`) | No translation between card and database. |
| Answer-key changes | — | Only when the written spec says so, never because of detector output | User rule 2026-12-02. |
| Unplanted GAP findings | — | DT-21595 (synthetic_v1) and DT-30827 (holdout) count as false positives in the benchmark | They look like genuine unplanted cases: ordinary deals whose GAP has a simulated payout of $0. Not relabelled. |
| GAP card lane | Gold card CA.CARS.GAP_NO_POSSIBLE_PAYOUT | DT.POLICY.GAP_NO_POSSIBLE_PAYOUT citing policy §8; Civ. Code §1784.42(a), (c) are context only; `gap_no_benefit` is no longer a CARS type | Team decision 2026-12-02 on the card's review question. |
| Paint protection card | voids_paint_warranty = true | Also state.vehicle.warranty_basic_remaining_months > 0; the projector records that field on VEHICLE_SELECTED | Team decision 2026-12-02. Three planted cases on used vehicles with no warranty left are now benchmark misses; the labels stay as the spec writes them. |
| 3-day notice price | Which price? | state.vehicle_price, reasoning kept in the card's review notes | Team decision: the Act's total price excludes taxes and fees, and the data has no dealer-installed items. |

## Phase 7

| Topic | Spec | Built | Why |
|---|---|---|---|
| Frontend "Approve" | No matching 8.3 state | New status and decision `accepted` (migration 0015): the reviewer accepts the deal as it stands; shown as Resolved; never counted as confirmed or dismissed | User decision 2026-12-02. fix_before_funding -> confirmed, escalate -> escalated, dismiss -> dismissed. |
| Decisions on open findings | open -> in_review by assignment | A decision on an open finding first records in_review (the decider becomes the reviewer), then the decision | The frontend has no separate assign-and-review step. |
| Evidence viewed | API records the evidence endpoint call | GET /findings/{id} returns the evidence and sets evidence_viewed_at; confirming without it is refused | The finding page is where the reviewer reads the evidence. |
| Hero priority score | Calibrate weights so the hero scores 87 | Spec weights kept (0.45 / 0.35 / 0.20, stage 1.2); the hero's late add-on alone reaches the cap, so the deal scores 100 | The spec forbids hard-coding the value; the demo script does not quote the backend score. The frontend prototype's own risk score is 96. |
| Reason codes | — | A reason code on the change behind a finding multiplies its confidence by 0.75 (data/scoring.yaml) and is listed in the evidence | User decision 2026-12-02. |
| Finding ids | F- sequence | The sequence starts at 2291; ids follow detection order, so the hero's ids depend on when it is evaluated | Matches the prototype's numbering without forcing it. |
| Hero's CARS finding | — | CA.CARS.LOWER_PAYMENT_WARNING has a <<PASTE>> quote, so it stays in draft and the backend hero shows only its four policy findings until the team fills in the quote and approves it | Unverified cards never go live. |
| Frontend vocabulary | Shapes match frontend/src/types | `type` is the frontend FindingType where one exists, otherwise the rule key's last part; `status` is the frontend status with `backend_status` alongside; `uncertainty` is 1 minus the confidence factor; `refund_exposure` is the card's exposure, `customer_exposure` the deal's total-of-payments rise | Phase 11 generates the frontend types from OpenAPI and adds the new types. |
| Assignee | User | May be null until someone decides or is assigned | No auto-assignment in v1. |
| Dashboard window | range=7d or 30d | The window ends on the last day with deal activity (`as_of`), not today | The demo data ends on 2026-11-30. |
| Notifications | notifications table | Group-wide notifications (user_id empty) share one read state | Enough for one compliance team per group in v1. |
| Evaluation bursts | Evaluate each new version | A deal.event_recorded handler skips when a later event of the deal exists; the later one evaluates the full state | Seeding posts thousands of events quickly. |
| Rule activation re-evaluation | Deals dated on or after effective_from | Open deals and deals contracted on or after effective_from | deal_current has no other date. |
| Approve endpoint | approved, then system activation | One request: approve (four-eyes), then activate now or schedule; a blocked activation leaves the version approved | 8.2 says the system activates immediately. |
| Sandbox | Builds events from the draft | Takes catalog events (as ingestion does) and returns rule results; the frontend sends its own UI shapes, adapted in phase 11 | One event format on the server. |
| Audit verify | Recompute the audit chain | Reads the whole chain as the owner role (a chain cannot be checked from a tenant-filtered subset; no row content is returned), plus every deal chain of the caller's group | |
| Admin reset | Reseed through the owner role | Local or demo only; truncates deals and everything derived (append-only truncate guards lifted inside the transaction), restarts finding ids, reseeds synthetic_v1 with the hero; the audit log is kept and records the reset | Erasing the audit history is never part of a reset. |
| SSE | /stream/queue | Worker publishes finding.opened to Redis channel dealtrace:queue:<group>; the API relays it with a 15 s heartbeat | |

## Phase 8

| Topic | Spec | Built | Why |
|---|---|---|---|
| LLM cache | Keyed by input_sha256, honours LLM_CACHE_MODE | Files in backend/data/llm_cache/<input_sha256>.json; read never calls the network (a miss is an error), readwrite fills the cache | A rehearsal with readwrite lets demo day run offline with read, and the cache survives a database reset. |
| Structured output | ChatMistralAI with structured output into RuleCardDraft | ChatMistralAI(temperature=0) asked for a JSON object, parsed into the rulecard-v1 model (RuleCardDraft is RuleCard); up to 2 retries with the validation error | One parser for AI, gold and human cards; the same error text goes back to the model. |
| Missing key | Stop and ask | The call fails with "MISTRAL_API_KEY is not set. Add it to backend/.env yourself"; the ai_draft_runs row records it; drafting stops, nothing is retried | The key is never asked for in chat. |
| What gets drafted | Changed sections | Level-1 subdivisions with at least 12 words (e.g. §1784.42(a)); their numbered items travel as retrieved context | One card per obligation; drafting every item separately would multiply calls without better cards. |
| Retrieval without embeddings | pgvector cosine | The six nearest sections by position in the same document version | Embeddings need the key (`dealtrace regwatch embed`). |
| Schema failure | Draft -> rejected | No version is created; the ai_draft_runs rows keep every attempt and its error | A card that never parsed has no rule key to file under. |
| Rejected drafts in the inbox | v_regulatory_inbox shows in_review items | GET /regwatch/inbox adds AI drafts rejected automatically in the last 30 days, with their reason | Spec: a needs_new_check draft is rejected and shown in the inbox. |
| Benchmark step | Through the dealtrace_eval role | Reads injected_issues as the eval role, scores the impact replay results, writes eval_runs (rule_draft_vs_gold); it never gates the hand-off | An independent signal, as 11.5 says. |
| Activation message | "Cannot activate: cited document is withdrawn" | Exactly that, with the document named; the approve endpoint keeps the approval and returns it as activation_error | The version stays approved; a human retires or edits it. |
| Replay ca_cars_act | Sections arrive as new versions | The stored CARS Act versions' level-1 subdivisions are queued as regwatch.sections_ready (the seed already holds the texts) | Re-fetching identical text would create no version. |
| Replay ftc_cars_withdrawal | A seeded draft cites the withdrawn rule | FTC.CARS.EXPRESS_CONSENT: the late add-on policy check as a US-FED card quoting the stored FR 2023-27997 text, with the policy card's tests; validated to in_review | The FTC rule is already withdrawn after load-seed; the demo shows activation being refused. |
| Edits | PATCH a draft or changes_requested | Editing changes_requested moves it back to draft, records the editor in edited_by (so they cannot approve it) and re-verifies the quotes | Four-eyes (8.2). |

## Phase 9

| Topic | Spec | Built | Why |
|---|---|---|---|
| Isolation Forest score | Score and percentile | Score = negated sklearn score_samples (higher = more unusual); percentile = rank among the training scores; outlier at the 95th percentile | One direction for every number the UI shows. |
| Offline check on synthetic_v1 | — | All 22 planted price outliers flagged (VSC 11, GAP 4, paint 7); about 5% of each product type flagged in total | The data the demo uses. |
| XGBoost labels | Planted = confirmed, other firings = dismissed | Planted and secondary labels both count as confirmed; firings come from evaluating every active rule on every deal | Secondary labels are expected findings (user decision 2026-12-02). |
| XGBoost metrics | AUC and Brier, split by deal | GroupShuffleSplit by deal (25% held out); on synthetic_v1 offline: AUC 0.78, Brier 0.187 over 379 firings | The stored model is refit on all rows after measuring. |
| Second opinion | Probability beside the score | The pipeline sets reviewer_confirm_prob on new and refreshed findings when an active model exists; never part of the score | 12.3. |
| ml.price_outlier paths | Active Isolation Forest | The pipeline reads product_price_scores of the active models for the deal | No outlier rule exists yet, but the path works. |
| Pricing segment | Segment | The vehicle's condition (new or used) | The catalog's segment is not in the deal events. |
| Detector benchmark | Through the dealtrace_eval role | Predictions from evaluating every active rule on every stored deal as the owner role; labels read as the eval role; a label expecting fire (planted or secondary) is a positive; unlabelled pairs are negatives | Detectors never see the answer key. |
| Draft vs gold | Field and citation match | Pairs a draft with the gold card of the same key, else the one sharing the most cited sections; field match over jurisdiction, category, severity, applies_to; citation and operation Jaccard | |
| Threshold suggestions | 12.2 | Grid of 10 steps between min and max; ties go to the value closest to the current one; no suggestion when nothing beats the current value; the rationale is empty when no key or cached answer is available | Mistral never chooses the value. |
| Accepting a suggestion | Creates a new draft version | The draft (origin threshold_change, effective tomorrow) copies the base version's citations and tests, then the validation job runs | Same law, same test deals; only the parameter changed. |

## Phase 10

| Topic | Spec | Built | Why |
|---|---|---|---|
| Streaming and the banned-word check | Stream tokens; post-check and one rephrase | Tool events stream live; the answer is checked before its tokens are sent; one rephrase; still banned -> the fallback answer | A word cannot be taken back once streamed. |
| Fallback answer | Pre-written answer | Built only from the tools' data (timeline, findings, evidence, verified quotes), opening with "Offline answer"; used without a key, on a timeout, on 401/429/5xx, and on a cache miss in read mode | Never invents anything, and works offline. |
| Answer cache | source = cached | data/llm_cache/assistant-<sha>.json keyed by model, prompt, deal, question and the deal's findings | A changed deal never serves a stale answer. |
| search_law_sections | pgvector top 5 | Keyword match over sections of documents in force (operative, effective, adopted), top 5 | Query embeddings need the key; the tool stays offline. |
| Evidence through the assistant | get_finding_evidence | Reads the finding without recording "evidence viewed" | Only the reviewer's own view counts for confirming (8.3), and the role is read-only. |
| Saving exchanges | assistant_threads and messages | Saved after the stream through the app role (the tools use the read-only assistant role); a `saved` event carries the thread id | |
| Prompt | prompts/assistant_v1.md from AGENT_PROMPT.md | AGENT_PROMPT.md (now with both labels) plus the 12.4 rules and the tool list | |


## Phase 11

| Topic | Spec | Built | Why |
|---|---|---|---|
| Frontend mocks | Remove every mock; each page runs on the backend | src/mocks, the seed generator and the in-browser detectors, synthetic generator, hash chain and dependency graph are deleted; src/lib/api.ts calls /api/v1 for every screen; unit tests keep a frozen fixture copy of the old seed (src/test/fixtures), never imported by the app | User decision 2026-12-02 (replaces the earlier "keep both modes"). |
| Frontend auth | Access token in memory, refresh cookie | http.ts keeps the token in memory, refreshes once on a 401 and retries; a reload restores the session through /auth/refresh and /me; the login form has no prefilled password; SSO says it is not set up | No token or secret in localStorage. |
| Endpoints the screens needed | Shapes from frontend/src/types | Added GET /lenders, GET /rules/{id}, POST /rules/{id}/impact-check, GET /users, /providers, /activity (dealer filter), /deals/{id}/activity (audit rows with hashes), /audit-log/facets, /search, what-if branches (migration 0016), POST /sandbox/evaluate-versions | One call per screen need, in the shapes the screens already used. |
| Impact check | Blast radius for a hypothetical change | Effective date and disable: exact counts over the rule's latest impact replay (the replay now stores each deal's basis date); threshold: the replay scaled (10% stricter flags about 7.5% more deals), marked basis = estimate | A threshold change has no replay of its own; the screen says it is an estimate. |
| Public ids in audit rows | | /audit-log and deal activity show F- and DT- numbers and rule keys instead of UUIDs; the stored row (and its hash) is unchanged | Links on the audit page open the right record. |
| Timeline events | | Quotes, approvals, products, rate, term and signature keep their own titles; every other catalog event arrives as OTHER with its event_type and payload and gets a title from it; "No reason recorded" shows only for catalog events that carry a reason code | The real event stream is richer than the prototype's ten types. |
| Finding types | | The frontend union gains the eight CARS law cards and FEE_AFTER_PRICE_ACCEPTED, with labels and lanes | Every backend finding has a label. |
| Synthetic jobs | Deal count and seed | Also take the deal mix (products per deal, VSC and GAP rates, issue rate), which scales the calibrated assumptions; after posting, every active rule is scored on the new batch against its answer key (not stored as a benchmark run); a failed job reports its error. The CSV download is the per-rule result (the server does not serve deals as a file) | The page's settings now change the generated data, and its scores are real. |
| Rule pause | Reason required | The rules page asks for the reason in a dialog before PATCH /rules/{id} | The API refuses a pause without a reason. |
| Regulatory inbox screen | 13.2 | /inbox lists the inbox with a live feed (SSE through fetch, so the token is sent); /inbox/versions/:id shows the card, the cited section text with the quote highlighted (GET /rule-versions/{id} now returns the section text, the span and conflicts), tests, validation and impact; approve, request changes, reject; suggestions, retirements and watchlist items are decided in the list | |
| Assistant panel | Live model | Streams from the backend; the header shows the model, a cached answer or the record-based fallback; feedback thumbs are kept for the session only (there is no feedback endpoint) | Never claims a live model for a fallback answer. |
| Settings | | Shows /integrations/status (model key set, model name, Open States, modes; never a key); "Add member" shows the `dealtrace users create` command; the reset dialog says what POST /admin/reset does (admins only) | No placeholder keys or pretend invitations. |
| Shared test database | | Integration modules use their own dealer and group names and assert only what they own | All modules run against one Postgres container. |
| Ingest and the broker (live-stack fix) | | The Celery publish for each stored event (a blocking call) ran on the API's event loop; under the seed's load it froze every request for up to 16 s and the seed timed out. Publishing now happens once per batch in a worker thread, with a bounded publish retry and 5 s Redis socket timeouts; the outbox sweeper still covers anything not enqueued | Found on the running stack: transactions sat idle in ClientRead while the loop was blocked. |
| Answer key cells (live-stack fix) | | Missing values in the label table (pandas NaN/NaT) are written as null; json.dumps refuses NaN | Postgres rejected the synthetic_v1 answer key ("Token NaN is invalid"). |
| Evaluation role and RLS (migration 0017) | Only dealtrace_eval reads injected_issues | A SELECT-only policy lets dealtrace_eval read injected_issues, findings and evaluations of every dealer group; every other role keeps tenant isolation | The benchmark, the reviewer-confirm model and the validation chain read the answer key without a dealer group and saw no rows. The role runs only in background evaluation jobs. |
| CLI and worker model registry | | Every CLI command and the Celery app import all model modules first | `legal load-seed` failed resolving legal_status_history.recorded_by -> users. |
| Embedding provider errors | | A 401/402/429/5xx from the embedding service skips the embeddings (keyword relevance instead); the law text is stored either way and `dealtrace regwatch embed` fills them in later | Law loading must not depend on a paid service. |
| Language model provider (2026-12-03) | Mistral (langchain-mistralai) | Groq through langchain-groq, default model openai/gpt-oss-120b (GROQ_API_KEY, GROQ_CHAT_MODEL), for drafting, threshold rationales and the assistant | User decision: the Mistral account had no plan (402) and the Gemini key's project had no free tier (403). |
| Embeddings | mistral-embed, 1024 dimensions | None: Groq has no embeddings API, so sections are stored without embeddings and law search and watchlist relevance use keyword matching; `dealtrace regwatch embed` says no provider is configured | The 1024-dimension column stays, ready for a provider. |
| Assistant without the model | Fallback answer built from the tools' data | Removed by user decision: when the model cannot answer (no key, limits, errors, banned words after the rephrase, a cache miss in read mode) the stream ends with `error` {message}, nothing is saved, and the panel shows the error with Retry | No answer is shown that the model did not write. |
| Assistant tools on the live stack | | Each tool's parameters reach the model as a schema built from its signature; tool calls run one at a time (the model calls them in parallel on one session), each in a savepoint; one retry on Groq's tool_use_failed; a recursion limit; ids in answers are normalised so citations link | Found on the running stack: parameterless tools made the model loop, and one failing tool aborted the turn. |
| Assistant role grants (migration 0018) | | SELECT on finding_reviews; the evidence tool reads only the finding and its reviews, never users | The tool failed with "permission denied"; the users table holds password hashes and stays closed to the role. |
| Drafting within the provider's limits | | The schema goes into the prompt compact and without titles, context sections that contain other included sections are left out, the answer budget is the per-request cap minus the prompt, a retry quotes at most 400 characters of the error; each section is drafted in its own savepoint; the same card drafted again creates no second version | Groq's free tier caps a request at 8,000 tokens and a day at 200,000. |
| Groq key failover | One key | GROQ_API_KEY_2 and _3: a 429 rests that key for Groq's retry-after and the request (or the assistant's whole turn) goes to the next key; a 413 does not switch keys; with one key Groq's client retries itself; /integrations/status shows the key count and the key in use | User request: keep working when one key's limit runs out. Limits are per Groq account. |
| AI test deals | test_gen_v1 | The prompt carries each payload field's type and limits from the catalog schemas, asks for exactly 4 short tests, and the answer may use up to 6,000 tokens; a deal number the catalog refuses is replaced (it does not matter to the rule); a failed test call keeps the draft without tests | Groq's tests were cut off or failed validation on details the old field-name list did not show. |
| Groq client retries | 1 retry with several keys (fail fast, switch key) | 5 retries with any key count (`llm.CLIENT_RETRIES`): Groq's client waits out a per-minute (TPM) 429 using its retry-after; a daily limit still ends in failover to the next key | On Windows the assistant's case summary failed: its turn passed 8,000 tokens a minute, and switching keys restarted the turn into the next key's per-minute limit. |
| Windows home | WSL copy at /home/samiksha/dealtrace | D:\dealtrace with `scripts/dev.ps1` (same commands as the Makefile); compose reads backend/.env per service, so `docker compose up --build` needs no --env-file; an optional root .env sets the project name and host ports; backend tests run in the backend image (Linux) with Testcontainers; initdb scripts run by exec in the test Postgres | User request. psycopg's async driver cannot run on Windows' default event loop, and a containerised test run cannot bind-mount its own paths. |
| Assistant cache key | backend model, or "none" without a key | the configured GROQ_CHAT_MODEL either way; `dealtrace demo warm` asks data/demo_questions.json through the app's path and, in read mode, builds no Groq client at all | Read mode must find answers saved with a key, and "zero Groq calls" should hold by construction. |
| Drafts that cannot move | draft -> rejected only by the system, and only for AI drafts | Activation rejects older drafts of the same rule as the system (`auto:superseded`; rejected, not superseded, so the pipeline never runs a card that was never in force; `dealtrace rules close-stale-drafts` for old ones); a reviewer may reject an AI draft still in draft, with a reason, and the inbox lists such drafts as `blocked_draft` | The four once-<<PASTE>> v1 gold drafts and two Groq drafts whose tests fail had no way out of draft, so the Regulatory inbox could never be emptied |
| Drafting answer budget | 3 characters a token; the rule card schema with the check union written four times; gpt-oss default reasoning | 3.5 characters a token (measured 3.7: 21,950 characters were 5,891 tokens), the check union once as $defs.Check, `reasoning_effort=low` for gpt-oss drafting | Every CARS Act prompt was 22-25k characters, so the answer budget was pinned at 512 tokens; the model spent them reasoning and Groq answered 400 json_validate_failed for 46 of 47 sections. Answer budgets are now 1,590-2,561 tokens and the whole replay drafts |
| Offline test-deal miss | CacheMiss from test generation stopped drafting for the rest of the batch | In read mode a missing test-deal answer leaves that draft without tests and drafting goes on; a missing draft answer still stops it | Groq refused one card's tests (json_validate_failed) while the cache was warmed, so the read-mode replay stopped there and skipped every later section |
