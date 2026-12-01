# Backend build status

Phases follow docs/BACKEND_SPEC.md section 15. From phase 2 on, the build runs with Docker off by agreement:
each phase is committed after ruff, mypy and the unit tests pass. Integration tests (Testcontainers) and
the "Done when" checks that need the running stack are listed here and run in one Docker pass later.

| Phase | Commit message | Unit checks | Docker verification |
|---|---|---|---|
| 0 Skeleton and infrastructure | phase 0 | done | done (stack healthy, health ok, Jaeger trace, make check) |
| 1 Database schema | phase 1 | done | done (31 schema tests, upgrade/downgrade cycle) |
| 2 Auth, tenancy, audit | phase 2 | done | pending |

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
