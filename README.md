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

## Run it (Windows, PowerShell, Docker Desktop)

Needs Docker Desktop (running), Node 20.19 or newer and Python 3.11 (only for `secrets`). On Linux, macOS or WSL the
Makefile has the same commands (`make up`, `make seed`, ...).

```powershell
.\scripts\dev.ps1 secrets     # creates backend/.env with generated values (never the model or Open States keys)
# add GROQ_API_KEY (and OPENSTATES_API_KEY) to backend/.env yourself (never paste keys in chat or commits)
.\scripts\dev.ps1 up          # builds and starts postgres, redis, minio, jaeger, api, worker, beat; applies migrations
.\scripts\dev.ps1 seed        # tenant, five demo users, the hero deal DT-10482 and 2,000 synthetic deals through ingestion
.\scripts\dev.ps1 llm-check   # Groq keys, model and answer cache (never prints a key)

docker compose exec api dealtrace legal load-seed
docker compose exec api dealtrace rules load-gold --by alex.morgan@harborline.example
```

`docker compose up --build` works on its own too: every service reads `backend/.env` itself. An optional root `.env`
(see [.env.example](.env.example)) sets the compose project name and the host ports.

Then review and approve the rule cards as Priya Shah in the app's **Regulatory inbox** (a version cannot be approved by
the person who loaded it). Approved cards evaluate every deal and open findings. Optional:

```powershell
docker compose exec api dealtrace ml train-iforest   # pricing outliers
docker compose exec api dealtrace ml train-xgb       # reviewer-confirm model
docker compose exec api dealtrace ml benchmark       # Accuracy page
.\scripts\dev.ps1 replay-demo   # offline RegWatch scenarios (CARS Act, FTC rule withdrawal)
.\scripts\dev.ps1 tamper-demo   # change one stored event, show the broken hash, restore it
```

Frontend:

```powershell
.\scripts\dev.ps1 web          # http://localhost:5173 (proxies /api to the API port, 8000 by default)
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

Groq's free tier allows 8,000 tokens a minute (so also per request) and about 200,000 tokens a day. One assistant
answer uses roughly 10,000 to 30,000 tokens, so it takes a few minutes (Groq's client waits out the per-minute limit)
and a free key gives a few dozen answers a day. For a demo, ask the questions once with
`LLM_CACHE_MODE=readwrite` (answers are saved under `backend/data/llm_cache`), then run with `LLM_CACHE_MODE=read`.
`.\scripts\dev.ps1 demo-warm` does this for the questions in `backend/data/demo_questions.json` and the replay drafting,
then asks them again in read mode, where no Groq client exists: every answer must come from the cache. The cache in
the repository already holds the six demo questions and the whole CARS Act replay; the click-through, the exact
questions and the expected output are in [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Checks

```powershell
.\scripts\dev.ps1 test   # backend ruff, mypy --strict, pytest (unit and Testcontainers integration) in a Linux
                         # container, then frontend typecheck, lint, tests and build
```

On Linux, macOS or WSL: `make check`, `make types` (regenerates frontend/src/types/api.gen.ts and type-checks), and
`cd frontend && npm run typecheck && npm run lint && npm test && npm run build`.

## Security notes

- `backend/.env` holds every secret and is git-ignored; `backend/.env.example` lists the names with empty values.
- The browser keeps the access token in memory only; the refresh token is an httpOnly cookie.
- Every tenant table has row-level security; the assistant runs on a read-only database role.
- Findings say "Potential violation – human review required" (CARS Act) or "Policy check – review recommended"
  (internal policy). A person makes every decision.
