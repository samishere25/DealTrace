# DealTrace

An F&I (finance and insurance) compliance and fairness auditor for car dealerships. DealTrace checks how a deal got to
its final contract, not only the contract: every change is an immutable, hash-chained event; each version is compared
with the one before and checked against the rules in force on the deal date (California CARS Act, and Harborline's
internal policy); add-ons are tested for real benefit to this buyer; findings are ranked by refund and customer
exposure; an assistant drafts the case summary; and a person decides before the lender funds the deal.

Built by Team Codeies for Tekion's Tek-Qubit: Women of Impact 2026. All dealers, people and deals are synthetic and
fictional. Law text is quoted for review and is not legal advice.

## Layout

| Path | What it is |
|---|---|
| `backend/` | FastAPI, Postgres 16 + pgvector, Redis, Celery, MinIO, OpenTelemetry. Event store, rules engine, findings, RegWatch, ML, assistant |
| `frontend/` | React 18 + Vite web app; every screen reads the backend API ([frontend/README.md](frontend/README.md)) |
| `docs/` | [BACKEND_SPEC.md](docs/BACKEND_SPEC.md), [SYNTHETIC_DATA_SPEC.md](docs/SYNTHETIC_DATA_SPEC.md), [BACKEND_DECISIONS.md](docs/BACKEND_DECISIONS.md), [BACKEND_STATUS.md](docs/BACKEND_STATUS.md), the internal policy |

## Run it (WSL2 with Docker Desktop)

```bash
make secrets          # creates backend/.env with generated values (never the model or Open States keys)
# add GROQ_API_KEY (and OPENSTATES_API_KEY) to backend/.env yourself (never paste keys in chat or commits)
make up               # builds and starts postgres, redis, minio, jaeger, api, worker, beat; applies migrations
make seed             # tenant, five demo users, the hero deal DT-10482 and 2,000 synthetic deals through ingestion

docker compose --env-file backend/.env exec api dealtrace legal load-seed
docker compose --env-file backend/.env exec api dealtrace rules load-gold --by alex.morgan@harborline.example
```

Then review and approve the rule cards as Priya Shah in the app's **Regulatory inbox** (a version cannot be approved by
the person who loaded it). Approved cards evaluate every deal and open findings. Optional:

```bash
docker compose --env-file backend/.env exec api dealtrace ml train-iforest   # pricing outliers
docker compose --env-file backend/.env exec api dealtrace ml train-xgb       # reviewer-confirm model
docker compose --env-file backend/.env exec api dealtrace ml benchmark       # Accuracy page
make replay-demo      # offline RegWatch scenarios (CARS Act, FTC rule withdrawal)
make tamper-demo      # change one stored event, show the broken hash, restore it
```

Frontend:

```bash
cd frontend && npm install && npm run dev    # http://localhost:5173 (proxies /api to http://localhost:8000)
```

Demo sign-ins (password: `DEMO_PASSWORD` in `backend/.env`): `priya.shah@harborline.example` (compliance officer),
`marcus.reed@harborline.example` (auditor), `jordan.lee@harborline.example` (F&I manager, San Jose),
`dana.brooks@harborline.example` (legal reviewer), `alex.morgan@harborline.example` (admin: synthetic jobs, benchmark,
demo reset).

## Groq (the language model)

The review assistant, rule drafting from new law and threshold rationales use Groq (`GROQ_CHAT_MODEL`, default
`openai/gpt-oss-120b`). Groq has no embeddings API, so law sections are not embedded and law search uses keyword
matching. When Groq cannot answer, the assistant shows the error with Retry; it never makes up a substitute answer.

Keys from other Groq accounts can go in `GROQ_API_KEY_2` and `GROQ_API_KEY_3`: when a key hits its rate limit, the
request moves to the next key at once and the limited key rests until Groq's retry-after. Limits belong to a Groq
account, so a second key from the same account does not help. Settings shows how many keys are set and which is in use.

Groq's free tier allows 8,000 tokens per request and about 200,000 tokens a day. One assistant answer uses roughly
10,000 to 30,000 tokens, so a free key gives a few dozen answers a day. For a demo, ask the questions once with
`LLM_CACHE_MODE=readwrite` (answers are saved under `backend/data/llm_cache`), then run with `LLM_CACHE_MODE=read`.

## Checks

```bash
make check            # ruff, mypy --strict, pytest (unit and Testcontainers integration tests; needs Docker)
make types            # regenerate frontend/src/types/api.gen.ts from the OpenAPI document and type-check
cd frontend && npm run typecheck && npm run lint && npm test && npm run build
```

## Security notes

- `backend/.env` holds every secret and is git-ignored; `backend/.env.example` lists the names with empty values.
- The browser keeps the access token in memory only; the refresh token is an httpOnly cookie.
- Every tenant table has row-level security; the assistant runs on a read-only database role.
- Findings say "Potential violation – human review required" (CARS Act) or "Policy check – review recommended"
  (internal policy). A person makes every decision.
