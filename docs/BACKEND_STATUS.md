# Backend build status

Phases follow docs/BACKEND_SPEC.md section 15. From phase 2 on, the build runs with Docker off by agreement:
each phase is committed after ruff, mypy and the unit tests pass. Integration tests (Testcontainers) and
the "Done when" checks that need the running stack are listed here and run in one Docker pass later.

| Phase | Commit message | Unit checks | Docker verification |
|---|---|---|---|
| 0 Skeleton and infrastructure | phase 0 | done | done (stack healthy, health ok, Jaeger trace, make check) |
| 1 Database schema | phase 1 | done | done (31 schema tests, upgrade/downgrade cycle) |
| 2 Auth, tenancy, audit | phase 2 | done | pending |
| 3 Event store and finance engine | phase 3 | done (hero v1-v3 via projector, finance cross-check) | pending |
| 4 Ingestion, simulator, seed, deal API | phase 4 | done (both batches regenerated in catalog format; 53/53 and 52/52 checks) | pending |
| 5 RegWatch ingestion and legal status | phase 5 | done (22 official documents fetched into data/regwatch_seed; parsing and sections checked offline) | pending |
| 6 Rule engine, diff, benefit | phase 6 (1/3)-(3/3), review fixes | done: 17 cards (9 law, 8 policy), 93 fixture tests, 10 gold quotes verified against the stored leginfo text, benchmark recorded in SYNTHETIC_DATA_SPEC 9.5 (326 unit tests) | pending |
| 7 Findings pipeline and review API | phase 7 (1/3)-(3/3) | done: pipeline, lifecycle with accepted, scoring, every review endpoint, rule version approval, SSE (341 unit tests) | pending |
| 8 AI drafting, validation, Regulatory inbox | phase 8 (1/3)-(3/3) | done with a stubbed model: drafter, LLM cache, validation chain, NetworkX conflicts, retirements, inbox, replay scenarios (353 unit tests) | pending (needs Docker; the live draft run needs MISTRAL_API_KEY in backend/.env) |
| 9 ML, evaluation, feedback loop | phase 9 | done: features, Isolation Forest (22/22 planted outliers offline), XGBoost (AUC 0.78 offline), registry with hash check, detector benchmark, draft-vs-gold, threshold suggestions, endpoints (360 unit tests) | pending |
| 10 AI assistant | phase 10 | done with a stubbed model: nine read-only tools, ReAct agent, banned-word check, cache and fallback, SSE endpoints, saved threads (366 unit tests) | pending (live answers need MISTRAL_API_KEY) |

## Pending Docker pass

Run with Docker Desktop on, inside WSL:

```
cd ~/dealtrace
make up                      # rebuilds the image and applies new migrations
make check                   # includes every integration test
```

Phase 2 items to confirm:
- `tests/integration/test_auth_api.py`: login, /me, refresh rotation and reuse revocation, logout, lockout,
  IP rate limit, tenant isolation, F&I dealer scope, audit chain, X-API-Key.
- Migration 0012 (`dealers.city`, `dealtrace_api_client_by_key`) on the compose database.
- `dealtrace users create` against the compose database (seed users arrive in phase 4).

Phase 3 items to confirm:
- `tests/integration/test_event_store.py`: hero deal through the store (versions and deal_current), idempotent
  retry, 20 parallel appends give seq 1 to 20 with an intact chain, the tamper is reported at the exact seq,
  `rebuild-projections --check` finds no differences, checkpoint written and verified.
- Worker: `outbox.sweep` every 10 s and `events.checkpoint` every 15 min run in the `beat` container.
- CLI: `dealtrace verify --deal DT-10482` and `dealtrace rebuild-projections --check`.

Phase 4 items to confirm:
- `tests/integration/test_ingest_and_deals.py`: ingest the hero deal with the API key (then duplicates),
  read it as Priya (versions 566.40 / 633.15 / 547.26, events, integrity, search), F&I scope.
- `make up && make seed` finishes in under 10 minutes; `GET /api/v1/deals/DT-10482` shows the three payments.
- `POST /api/v1/synthetic/jobs` (as Alex Morgan, admin) runs in the worker and reports progress.
- The image now contains `data/` (calibration, reference tables, scenarios) for the seed.

Phase 5 items to confirm:
- `tests/integration/test_regwatch_load.py`: load-seed gives §1784.28 operative from 2026-10-01, the FTC CARS Rule
  withdrawn on 2026-02-12 with FR 2026-02866 as evidence, the old §2982 text repealed on 2026-10-01, and a
  second load creates no versions.
- `make up`, then inside the api container: `dealtrace legal load-seed` (raw files land in MinIO), then
  `dealtrace regwatch embed` once MISTRAL_API_KEY is set; sections then become searchable by vector.
- Beat: the four pollers and `legal_status.advance_dates` appear in the beat log; in replay mode a poll is a no-op
  after the first load.

Team tasks (spec 16): check each text in `backend/data/regwatch_seed/` against leginfo and the Federal Registe
and confirm the retrieval dates in `manifest.yaml`; confirm which version of §2982, §2985.8 and §11709.2 is which.

Phase 6 items to confirm:
- `GET /api/v1/deals/DT-10482/diff?from=1&to=3`, `/benefit-checks`, `POST /what-if` and
  `/dependency-graph?from=2&version=3` against the seeded database; the numbers are unit-tested on the projector.
- Rule version transitions against Postgres: the overlap exclusion when a new version is scheduled while an older
  one is active, the definition-frozen trigger, audit rows and the `rule.version_activated` outbox row.
- `tests/integration/test_load_gold.py`: migration 0014 on Postgres, then `rules load-gold`: 13 cards reach in_review (5 law, 8 policy),
  the four <<PASTE>> cards stay in draft with 5 quote mismatches, the policy document is adopted, nothing is approved,
  and a second load changes nothing.
- `make up && make seed`, then inside the api container: `dealtrace rules load-gold --by priya.shah@harborline.example`
  (impact replay over the seeded deals).

Team tasks (phase 6): paste the official text into the five <<PASTE>> quotes (§1784.41(b), (c)(1), (d), §1784.43(a)(1)(A),
(b)); two people verify each gold card and each policy card (README checklist); answer the review questions on
(answered 2026-12-02: GAP moved to the policy lane, paint needs warranty left, 3-day uses vehicle price); read the policy document
docs/policies/DEALTRACE_POLICY_v1.md.

Phase 7 items to confirm:
- Migration 0015 on Postgres; `tests/integration/test_findings_pipeline.py`: approved cards give the hero its four policy
  findings, a second evaluation opens nothing new, confirming before the evidence is read is refused, an auditor cannot
  decide, approve gives accepted.
- The worker evaluates on deal.event_recorded and re-evaluates on rule.version_activated; beat runs
  rules.activate_scheduled at 00:10 PT.
- GET /api/v1/stream/queue receives finding.opened after a new finding (Redis).
- The app role can update rule_versions through the approve endpoint (grants), and POST /admin/reset completes in a demo
  stack.

Phase 8 items to confirm:
- `tests/integration/test_drafting_pipeline.py` (stubbed model): good draft -> in_review, wrong quote ->
  auto:quote_mismatch, needs_new_check -> rejected, the seeded FTC draft cannot be activated.
- With MISTRAL_API_KEY in backend/.env and LLM_CACHE_MODE=readwrite: POST /api/v1/regwatch/replay {"scenario": "ca_cars_act"}
  drafts the CARS Act subdivisions; the drafts reach the inbox with verified quotes, tests and impact numbers; the cache
  files in backend/data/llm_cache are committed for the offline demo (LLM_CACHE_MODE=read).
- The inbox stream receives rule_version and retirement_proposal events.

Phase 9 items to confirm:
- `dealtrace ml train-iforest`, `dealtrace ml train-xgb` and `dealtrace ml benchmark` in the stack (artifacts in MinIO,
  ml_models active rows, eval_runs rows); GET /api/v1/metrics/accuracy shows synthetic_v1; pricing dispersion shows
  the planted outliers.
- The eval role can read injected_issues and insert eval_runs; the weekly feedback.weekly beat entry runs.

Phase 10 items to confirm:
- `tests/integration/test_assistant_readonly.py`: the assistant role cannot insert, update or delete.
- With the key: POST /api/v1/deals/DT-10482/assistant/messages {"message": "Why was F-2291 flagged?"} streams tool events, an
  answer naming the rule and quoting the verified section, and done.source = live; without the key, source = fallback.

