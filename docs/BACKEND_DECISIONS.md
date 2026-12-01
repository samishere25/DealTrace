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
| Hash test vectors | Five vectors | `tests/fixtures/hash_vectors.json`, generated independently with `json.dumps(sort_keys=True)` on ASCII data | For such data that equals RFC 8785, so the vectors check our implementation against a second one. |
