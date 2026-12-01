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
