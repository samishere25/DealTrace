# Backend build status

The backend was built in phases 0 to 11. Phases 2 to 10 were built with Docker off by agreement; the Docker
pass ran on 2026-12-02 with phase 11 (integration tests and the running stack). The checklist used for that pass is
kept below.

| Phase | Commit message | Unit checks | Docker verification |
|---|---|---|---|
| 0 Skeleton and infrastructure | phase 0 | done | done (stack healthy, health ok, Jaeger trace, make check) |
| 1 Database schema | phase 1 | done | done (31 schema tests, upgrade/downgrade cycle) |
| 2 Auth, tenancy, audit | phase 2 | done | done (Docker pass 2026-12-02) |
| 3 Event store and finance engine | phase 3 | done (hero v1-v3 via projector, finance cross-check) | done (Docker pass 2026-12-02) |
| 4 Ingestion, simulator, seed, deal API | phase 4 | done (both batches regenerated in catalog format; 53/53 and 52/52 checks) | done (Docker pass 2026-12-02) |
| 5 RegWatch ingestion and legal status | phase 5 | done (22 official documents fetched into data/regwatch_seed; parsing and sections checked offline) | done (Docker pass 2026-12-02) |
| 6 Rule engine, diff, benefit | phase 6 (1/3)-(3/3), review fixes | done: 17 cards (9 law, 8 policy), 93 fixture tests, 10 gold quotes verified against the stored leginfo text, benchmark recorded in SYNTHETIC_DATA_SPEC 9.5 (326 unit tests) | done (Docker pass 2026-12-02) |
| 7 Findings pipeline and review API | phase 7 (1/3)-(3/3) | done: pipeline, lifecycle with accepted, scoring, every review endpoint, rule version approval, SSE (341 unit tests) | done (Docker pass 2026-12-02) |
| 8 AI drafting, validation, Regulatory inbox | phase 8 (1/3)-(3/3) | done with a stubbed model: drafter, LLM cache, validation chain, NetworkX conflicts, retirements, inbox, replay scenarios (353 unit tests) | done on the stack with the model unavailable (Mistral answered 402: no active plan); drafting and live answers wait for the plan |
| 9 ML, evaluation, feedback loop | phase 9 | done: features, Isolation Forest (22/22 planted outliers offline), XGBoost (AUC 0.78 offline), registry with hash check, detector benchmark, draft-vs-gold, threshold suggestions, endpoints (360 unit tests) | done (Docker pass 2026-12-02) |
| 10 AI assistant | phase 10 | done with a stubbed model: nine read-only tools, ReAct agent, banned-word check, cache and fallback, SSE endpoints, saved threads (366 unit tests) | done on the stack with the model unavailable (Mistral answered 402: no active plan); drafting and live answers wait for the plan |
| 11 Frontend switch-over, hardening | phase 11 (1/3)-(3/3), fixes | done: no frontend mocks, every screen on /api/v1, Regulatory inbox screen, new UI endpoints, impact check, live-stack fixes (373 backend unit, 62 integration, 144 frontend tests) | done |

## Docker pass (2026-12-02)

Stack: `make up` (migrations to 0017), `make seed` (2,000 deals, 50,778 events, answer key 727 rows), `legal load-seed`
(22 documents, 397 sections, no embeddings: the model key had no active plan), gold cards (8 policy and 5 law cards
active after review as Priya; 4 law cards wait for their <<PASTE>> quotes), 279 open findings (the hero DT-10482 has
F-2292 to F-2295), Isolation Forest per product, XGBoost (AUC 0.916), detector benchmark on synthetic_v1 (precision
0.835, recall 1.0, F1 0.910), replay and tamper demos. A smoke run over every endpoint the frontend uses passed (0
failures); the assistant streams tool steps, tokens, done (source fallback) and the saved thread.

Fixed on the way (see BACKEND_DECISIONS phase 11): the blocking Celery publish on the API event loop (the seed timed
out), NaN in the answer key, the eval role and RLS (migration 0017), model registration in the CLI and worker, the
image missing prompts/, embedding errors stopping law loading.

Language model (2026-12-03): Mistral (402, no plan) and Gemini (403, no free tier for the project) were tried and
replaced by Groq (openai/gpt-oss-120b). On the stack: the assistant answers live with its nine tools on the read-only
role (case summary and follow-ups, with evidence and rule keys); the CARS Act replay drafted with Groq gave 4 cards
whose quotes verify against the law (ADDON_DISCLOSURE_REQUIRED, AVAILABILITY_TOTAL_PRICE, GAP_DEFINITION,
TOTAL_AMOUNT_DISCL) and rejected the rest automatically (needs_new_check for facts the deal events do not carry, one
quote mismatch). Fixed on the way: tool parameter schemas, serial tool calls with savepoints, migration 0018
(assistant reads finding_reviews), citation clean-up, prompt and answer sizes within Groq's per-request cap, one
savepoint per drafted section, no duplicate versions.

Key failover (2026-12-03): with two keys set, key 1 at its daily limit rested and key 2 answered the assistant and
test generation. Three of the four Groq drafts now carry 4 AI test deals each; the validation chain keeps them in
draft because their tests disagree with the cards (for example the card fires when the disclosure is present), which
is the gate working: a reviewer fixes the card or its tests before review.

## Demo readiness (2026-12-04)

- Rule versions: 17 active (9 law, 8 policy), none in draft or in review, no `<<PASTE>>` left. The four once-<<PASTE>>
  law cards were approved by Priya Shah; approving CA.CARS.LOWER_PAYMENT_WARNING added a fifth finding to the hero
  DT-10482 (F-2584), whose refund exposure is now 27,324.88. Its payments stay 566.40 / 633.15 / 547.26 and its total
  of payments 39,402.96.
- Every AI draft was decided: the first four Groq drafts and the eight from the full CARS Act replay were rejected by a
  reviewer with a reason (docs/AI_DRAFT_REVIEW.md has the first round); the rest were closed by the system
  (auto:quote_mismatch, auto:needs_new_check). Fixed on the way: a reviewer can reject an AI draft that never reached
  review (inbox type blocked_draft), activation closes older drafts of the same rule (auto:superseded), drafting
  prompts leave the answer room under Groq's 8,000-token request cap, and an offline test-deal miss no longer stops
  the replay.
- Answer cache: the six demo questions and the whole CARS Act replay (45 draftable subdivisions with their test deals).
  With LLM_CACHE_MODE=read and no Groq keys, `dealtrace demo warm --mode read` and `dealtrace demo replay` finish with
  zero model calls. The click-through is in docs/DEMO_SCRIPT.md.
- Pre-sign guard, evidence packs and customer QR links (migration 0019: evidence_packs, customer_links). On DT-10482
  the pre-sign check is red with 4 warnings (CA.CARS.LOWER_PAYMENT_WARNING plus 3 policy) at 547.26 / 39,402.96; ticking
  the lower-payment disclosure resolves the red one. An exported pack verifies (6 checks), `demo tamper-pack` turns it
  to Mismatch and `--restore` back to Verified; object lock refuses deleting the original. The customer page shows
  547.26 / 39,402.96 / 7.90% / 72 months and returns 404 once the link is turned off. None of this writes a deal event.
- Role-aware screens and role sign-ins. The demo users sign in as compliance@, fimanager@, auditor@, legal@ and
  admin@harborline.example (seed moves the old name addresses on an existing database, keeping user ids). The web app
  greys out what the signed-in role cannot do and says who can (src/app/permissions.ts mirrors app/auth/permissions.py);
  the inbox and audit log show a locked state instead of a refused request. The API still checks every action.
- Escalations name who they go to (migration 0020: finding_reviews.escalated_to, notification kind finding_escalated).
  Escalate asks for a compliance officer or legal reviewer other than yourself; they become the assignee and get a
  notification. The audit row now carries the note and the recipient. Findings show an Escalated status with its own
  queue tab; the decision history shows a decision once (the in_review step it passes through is hidden) and names the
  recipient; evidence packs gain a Review decisions table (time, finding, decision, by, note).
- Law time machine (`/tools/time-machine`) and F&I conversation check (`/tools/conversation`) merged from GitHub.
  The conversation tables are migration 0021 (after escalation's 0020). Running a conversation check needs the
  add_finding_notes right; the page greys out its buttons for other roles.
- Ask DealTrace (2026-12-14): a group assistant next to the deal assistant. POST and GET /api/v1/assistant/messages
  stream and list answers about everything the user can see, with eight read-only tools on the assistant role
  (get_overview, search_findings, my_work, get_deal_summary, get_finding, plus the three rule and law tools) and its
  own prompt (prompts/assistant_group_v1.md). Threads have no deal; cached answers are per user and role
  (llm_cache/assistant-group-*.json). The web app opens it from an Ask DealTrace button in the top bar and a card on
  the dashboard, with one-click questions for each role; [F-…] and [DT-…] in answers link to their pages. It cannot
  act: no decisions, no edits.
- Agent guardrail (2026-12-14): POST /api/v1/agent/precheck for AI agents (X-API-Key with the precheck:run scope,
  `dealtrace agent key` creates one and shows it once) answers block / allow_with_warnings / allow with each fired
  rule's cited text and fix; every check is an AGENT_PRECHECK audit row with actor type ai. `dealtrace agent mcp` serves
  the same check as the MCP tool dealtrace_precheck (stdio JSON-RPC, stdlib only). POST /api/v1/agent/demo runs a
  scripted agent (oil-change plan on EV deal DT-20009: blocked under §1784.42(a), removed, allowed); the web app shows
  it at /tools/agent-guard. Draft menus can now carry product coverage (for example oil_changes).
- Conversation check (migration 0022): a check needs consent_confirmed (all-party consent), refused with 422 before
  any audio is read; recordings keep timed segments (Whisper verbose_json segments, or [mm:ss] stamps in a pasted
  transcript) and each claim stores quote_time_s, shown as mm:ss on its card.
- Customer page in Spanish (2026-12-15): GET /api/v1/public/customer/{token}?lang=es returns the backend-written texts
  (optional-product note, three-day notice, product names) in Spanish with a courtesy-translation line ("el contrato
  firmado es el que cuenta"); any other language is 422. The page has an English | Español switch (default from
  ?lang=, else the browser language). The QR dialog picks the customer's language and sends the link with the phone's
  own SMS app (sms: link) or WhatsApp (wa.me); no SMS service and no key.
- Net refund exposure (2026-12-15): the plain sum of open findings stays as the upper bound; the net counts each
  dollar once, grouped by the rule card's exposure.path (app/review/exposure.py): products as a union, finance charge,
  fees and vehicle price once each, and the change in total of payments against products + finance charge (larger
  side only). DealOut has net_refund_exposure and exposure_pools; the dashboard KPI and the assistants' get_deal and
  get_overview carry both. DT-10482: net 11,402.96, upper bound 27,324.88.
- Rules and inbox clean-up (2026-12-15): the Rules page loads every rule (it stopped at 50, hiding 11 active ones) and
  opens on Active, with Waiting, Rejected AI drafts and All tabs; RuleOut.version_status says which. The inbox opens on
  Needs decision; rejected AI drafts are their own tab, with the validation chain's codes as sentences.
- Dashboard (2026-12-15): findings per day and the period comparison count a finding from when its deal change
  happened (first event of version_to), not from when a seed or rule activation stored it; exposure by rooftop shows
  the net; a rooftop-scoped user's heading names their rooftops (DashboardSummary.scope_dealers); the activity feed
  says what happened on which deal and folds back-to-back repeats.
- One-click demo sign-in (2026-12-16): the login page lists the five seeded demo users (app/auth/demo.py) with what
  each role may do; a click signs in without a password (POST /auth/demo-login, audited as USER_LOGIN with method
  demo_one_click). Only those five addresses, and only while DEMO_QUICK_LOGIN is true; set it false on any deployment
  others can reach.
- Customer QR (2026-12-16): the web app sends its own Wi-Fi address when it creates a link (vite.config.ts finds it
  when the dev server runs with --host), so the QR keeps working when the router hands out a new address; the QR
  follows the chosen language (qr_svgs), and "Open on this laptop" opens the same page locally.
- Customer page in eight languages (2026-12-16): English, Spanish, Chinese, Vietnamese, Korean, Tagalog (the five
  California's Civil Code 1632 names for translated consumer contracts), Hindi and Punjabi. Server texts are in
  app/customer/texts.py, page texts in frontend features/customer/i18n.ts; every translated legal line carries a
  courtesy-translation note. The page and the QR dialog use a language dropdown; the QR dialog gets one QR per language
  (qr_svgs), each drawn as a single SVG path (about 5 KB instead of 79 KB). Any other ?lang= is 422. The translations
  should be checked by a native speaker before real customers see them.
- Legal reviewer actions in the web app (2026-12-17): the Regulatory inbox's Law sources dialog lists every tracked law
  with its legal status, and a legal reviewer records a new one (withdrawn, repealed, stayed, ...) with the legal date
  and a reason (POST /regwatch/documents/{id}/status; DocumentOut.next_statuses lists the allowed ones, the latest
  stored version is the evidence when none is named, the reason goes in the LEGAL_STATUS_CHANGED audit row). An ended
  law still only creates retirement proposals. On a finding escalated to legal, a legal reviewer adds a legal note
  (POST /findings/{id}/legal-note, new action add_legal_note, migration 0023: finding_reviews decision 'legal_note'):
  it never changes the status, shows in the decision history and the evidence pack, and notifies whoever escalated it.
- Deal report (2026-12-17): the deal page's Export report downloads a PDF (GET /deals/{id}/report): summary, versions,
  findings, decisions, pre-sign record and event list, without the hashes and Merkle proof, not stored or retained.
  It logs DEAL_REPORT_EXPORTED. The evidence pack stays the retained record.
- Navigation (2026-12-17): Accuracy, Law time machine, Conversation check, Agent guardrail and Synthetic data moved
  from the sidebar to a More tools dropdown in the top bar (and stay in the command palette).
- Run RegWatch (2026-12-16): a button in the Regulatory inbox (POST /regwatch/demo-run) sends the next tracked law
  section with no AI draft (app/regwatch/demo_run.py) through the real drafting pipeline; the card under the header
  shows each step and the outcome (waiting for a reviewer, or closed by the checks with the reason).
- Checks (2026-12-16): backend 562 passed (ruff, mypy, unit and integration), frontend 191 passed plus build; the audit log and all
  2,050 deal chains verify; the tamper demo breaks seq 5 and restores it.

Open:
- CI's pip-audit ignores PYSEC-2026-4403..4406 (orjson 3.13.0, no fixed release as of 2026-12-15; pulled in by
  langgraph and langsmith, not imported by DealTrace). Upgrade orjson and drop the ignores when a fix ships.
- Groq has no embeddings, so law search and watchlist relevance use keyword matching (vector search stays empty).
- `make seed` took about 15 minutes on a 7 GB WSL (spec target 10). The Windows copy (D:\dealtrace) started from a
  pg_dump of that database instead of a new seed.
- The running stack reads LLM_CACHE_MODE from backend/.env (it was `off` on 2026-12-04); set it to `read` or
  `readwrite` before a demo (docs/DEMO_SCRIPT.md, step 2).

## Checklist used for the Docker pass

Run with Docker Desktop on, from the repo root in PowerShell (or `make up` and `make check` on Linux, macOS, WSL):

```
.\scripts\dev.ps1 up         # rebuilds the image and applies new migrations
.\scripts\dev.ps1 test       # backend checks in a Linux container (every integration test), then the frontend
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
- `make up && make seed`, then inside the api container: `dealtrace rules load-gold --by compliance@harborline.example`
  (impact replay over the seeded deals).

Team tasks (phase 6): ~~paste the official text into the five <<PASTE>> quotes (§1784.41(b), (c)(1), (d), §1784.43(a)(1)(A),
(b))~~ done 2026-12-03 from the stored leginfo pages (a fresh fetch was refused by the site's bot check); two people verify each gold card and each policy card (README checklist); answer the review questions on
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

