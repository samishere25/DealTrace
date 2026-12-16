# DealTrace

**An F&I compliance and fairness auditor for car dealerships. It checks how a deal reached its final contract, not
only the contract itself.**

Built by [samishere25](https://github.com/samishere25) (Team Codeies) for Tekion's *Tek-Qubit: Women of Impact 2026*,
problem statement *F&I Compliance & Fairness Auditor*.

> All dealers, people and deals in this repository are synthetic and fictional. Law text is quoted for review and is
> not legal advice.

---

## The problem

The F&I (finance and insurance) office is where a dealership sells add-ons such as GAP, service contracts and
tire-and-wheel plans, and where it sets the loan rate and term. Most compliance tools look only at the final signed
contract. By the time it is signed, the important questions are hidden:

- Was GAP added *after* the buyer had agreed on the price?
- Was the term stretched so the monthly payment barely moved while products were added?
- Was the rate raised *after* credit was approved?
- Did anyone write down why?

California's CARS Act (Civil Code 1784.20 to 1784.44, in force from 1 October 2026) makes several of these duties law.

## What DealTrace does

1. **Records** every change to a deal (price, add-ons, APR, term, documents) as an immutable event in a SHA-256 hash
   chain, so any later edit is detectable.
2. **Compares** each deal version with the one before (a semantic diff, not a text diff).
3. **Checks** every version against the rules in force on the deal date: the CARS Act (law lane) and the dealer
   group's internal policy (policy lane).
4. **Tests benefit**: can each add-on actually help *this* buyer (loan-to-value, warranty overlap, coverage already
   owned)?
5. **Ranks** findings by refund exposure and customer exposure.
6. **Drafts** the case summary with an assistant that reads the deal through read-only tools and cites the record.
7. **Leaves the decision to a person** before the lender funds the deal.

Law-lane findings read **"Potential violation – human review required"**. Policy-lane findings read **"Policy check –
review recommended"**. DealTrace flags; a reviewer decides.

### Three moments around the signature

| When | Feature | What it does |
|---|---|---|
| Before signing | **Pre-sign guard** | Dry-runs every active rule on the draft menu while the F&I manager edits it. Red = CARS Act, amber = policy, green = clear. Each warning shows the section, the exact quote, why it fires and a suggested fix. Accepting terms over a red warning needs a written override reason, which goes in the hash-chained audit log. |
| After signing | **Evidence pack** | One click builds a ZIP: a PDF (deal summary, findings with the law quoted and the rule version, pre-sign warnings and overrides, event timeline, hash chain and Merkle proof), `manifest.json` and `SHA256SUMS`. Stored in object-locked storage for 2 years. The **Verify pack** page shows *Verified*, or *Mismatch* if a stored copy was changed. |
| For the buyer | **Customer QR page** | A random, revocable 30-day link to a phone page with no sign-in. In plain English: the vehicle, each add-on marked "Optional – not required", cash price, APR, term, monthly payment, total of payments, the 3-day cancellation notice and the dealer contact. Never findings, buy rate, markup, staff notes or full names. |

## Features

| # | Feature | Where |
|---|---|---|
| 1 | Dashboard: open findings, severity, refund exposure, decision time | `/` |
| 2 | Review queue with filters, saved views, bulk actions and CSV export | `/queue` |
| 3 | Deal timeline replay, event by event | Deal → Timeline |
| 4 | Version diff and forensics | Deal → Versions & diff |
| 5 | Customer outcome (benefit) simulator | Deal → Benefit checks |
| 6 | Rules engine with effective dates, versions and per-group toggles | `/rules` |
| 7 | Blast radius: which deals a rule change would affect, before approval | `/rules/:id/blast-radius` |
| 8 | Review assistant: streamed answers with tool steps and citations | Deal and finding pages |
| 9 | What-if branches: change APR, term or an add-on and see the impact | Deal → What-if |
| 10 | Dependency graph: what recalculates when a term changes | Deal → Dependency graph |
| 11 | Pricing dispersion: add-on prices against peers, outliers flagged | `/insights/pricing` |
| 12 | Synthetic data generator with a planted answer key | `/tools/synthetic` |
| 13 | Accuracy metrics: precision, recall, F1, confusion matrix | `/insights/accuracy` |
| 14 | Audit log with hash-chain verification (audit log and every deal) | `/audit` |
| 15 | Live deal sandbox with scenario presets | `/tools/sandbox` |
| 16 | Regulatory inbox: rule drafts from new law, with the cited text; approve, request changes or reject | `/inbox` |
| 17 | Pre-sign guard | Deal → **Pre-sign check** |
| 18 | Evidence pack export and verification | Deal → **Export evidence pack**, `/evidence/verify` |
| 19 | Customer QR page | Deal → **Customer QR**, public `/t/:token` |
| 20 | **Law time machine**: move the rulebook to any date and replay stored deals against it | `/tools/time-machine` |
| 21 | **F&I conversation check**: what was said in the F&I room, against what the deal records; all-party consent confirmed first, each statement timed (mm:ss) | `/tools/conversation` |
| 22 | **Ask DealTrace**: a group-wide assistant with questions for each role; answers link every finding and deal it names | Top bar on every page, Dashboard card |
| 23 | **Agent guardrail**: AI agents call the pre-sign check (API key or MCP tool `dealtrace_precheck`) before offering a menu; block with the cited law, every check in the audit chain | `/tools/agent-guard` |

Plus sign-in with roles, settings, notifications and a command palette (**Ctrl/Cmd+K**).

### The two newest features

**Law time machine** (`/tools/time-machine`). Production judges each deal by the rules in force on its own date, so
a rule that takes effect tomorrow says nothing about a deal closed last year. The time machine pins the whole
rulebook to one chosen date and replays the stored deals against it, next to what each deal was actually judged by.
That answers the question a dealer group has before a new law lands: *if this were in force, how many of our closed
deals would fail, and what is the exposure?* Approved and scheduled versions count too, so a date in the future is a
real answer rather than a blank. It is a simulation: no findings, no deal events, no audit entries and no impact
rows are written, so dragging the slider cannot touch the record. Unlike the blast radius, which reads one rule's
stored impact replay, the time machine evaluates every rule live against real deals.

**F&I conversation check** (`/tools/conversation`). Most compliance tools read the contract. The money is often lost
in what was *said*: an optional add-on described as required, a payment quoted below the one on the contract, a rate
that is not the rate. Paste a transcript or upload a recording (transcribed with Groq Whisper, then dropped - only
its SHA-256 is kept, because a voice recording is personal data the checker does not need). The language model's only
job is to find statements and quote them word for word; a quote that is not in the transcript is thrown away. Every
verdict is then decided **in code** against the projected deal state, so the same words and the same deal always give
the same answer and a reviewer can see the number that disagreed: *the record disagrees*, *the record agrees*, or *a
reviewer decides*. Findings use the same two lanes as the rest of DealTrace, and the transcript's SHA-256 goes into
the hash-chained audit log.

## The hero deal: DT-10482

One seeded deal shows the whole story. Three versions:

| Version | Monthly payment | What changed |
|---|---|---|
| v1 | $566.40 | Price agreed, 60 months |
| v2 | $633.15 | GAP ($900) and a service contract ($2,400) added after credit approval, no reason recorded |
| v3 | $547.26 | Term stretched from 60 to 72 months: a lower payment, but $39,402.96 in total |

DealTrace opens five findings on it (one CARS Act, four policy). Counting each dollar once, the refund exposure is
$11,402.96; adding every finding up gives the upper bound, $27,324.88 (two findings claim the same finance charge). The pre-sign guard
shows the same deal would have been stopped before signing. The full click-through is in
[docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## How it works

```text
          DMS events / sandbox / synthetic generator
                           │
                           ▼
   ┌───────────────────────────────────────────────┐
   │ Event store (append-only, SHA-256 hash chain) │──► Merkle checkpoints (15 min)
   └───────────────────────────────────────────────┘
                           │ projector
                           ▼
          deal versions ──► semantic diff ──► finance engine (Decimal)
                           │
                           ▼
   ┌───────────────────────────────────────────────┐
   │ Rule engine: rule cards with effective dates, │◄── Regulatory inbox ◄── RegWatch
   │ law lane (CARS Act) + policy lane             │    (people approve)     (official law text)
   └───────────────────────────────────────────────┘
                           │
                           ▼
     findings ──► priority score (exposure) ──► review queue ──► human decision
                           │                                          │
            ML signals (Isolation Forest, XGBoost)        hash-chained audit log
```

- **Rules are data.** Each rule is a versioned card with a citation, an exact quote, an effective date and test deals.
  A new version is drafted (by a person or the language model from new law text), validated (every quote is checked
  word for word against the official text; its test deals must pass; an impact replay runs over every deal), and only
  then approved by someone other than its author. The model never activates a rule.
- **Money is exact.** Every amount is a `Decimal`; payment and total-of-payments math lives in one finance engine.
- **Tamper evidence.** Deal events and the audit log are append-only and hash-chained; deal chains roll up into
  Merkle checkpoints, and the evidence pack carries an inclusion proof.
- **Tenancy.** Every tenant table has row-level security; the assistant runs on a read-only database role.

## Tech stack

| Layer | Tools |
|---|---|
| API | Python 3.11, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, server-sent events |
| Data | PostgreSQL 16 + pgvector, Redis, MinIO (S3, object lock) |
| Jobs | Celery worker and beat |
| Rules and analysis | NetworkX (rule conflicts and dependency graph), DeepDiff, scikit-learn Isolation Forest, XGBoost |
| Language model | Groq (`openai/gpt-oss-120b`) through LangGraph, with an answer cache for offline demos |
| Documents | reportlab (evidence PDF and QR code) |
| Observability | OpenTelemetry, Jaeger, structlog |
| Web app | React 18, TypeScript (strict), Vite, Tailwind CSS v4, shadcn/ui, TanStack Query and Table, Recharts, React Flow |
| Quality | ruff, mypy `--strict`, pytest with Testcontainers (real Postgres), Vitest, ESLint, GitHub Actions |

## Run it locally

Needs Docker Desktop (running), Node 20.19 or newer, and Python 3.11 (only for generating secrets).

**Windows (PowerShell):**

```powershell
.\scripts\dev.ps1 secrets     # creates backend/.env with generated values
# add GROQ_API_KEY (and optionally OPENSTATES_API_KEY) to backend/.env yourself
.\scripts\dev.ps1 up          # builds and starts postgres, redis, minio, jaeger, api, worker, beat; runs migrations
.\scripts\dev.ps1 seed        # tenant, demo users, the hero deal DT-10482 and 2,000 synthetic deals
docker compose exec api dealtrace legal load-seed
docker compose exec api dealtrace rules load-gold --by admin@harborline.example
.\scripts\dev.ps1 web         # the app on http://localhost:5173
```

**Linux, macOS or WSL:** the Makefile has the same steps (`make secrets`, `make up`, `make seed`, ...), then
`cd frontend && npm ci && npm run dev`.

Then sign in as Priya Shah and approve the rule cards in the **Regulatory inbox** (a version cannot be approved by the
person who loaded it). Approved cards evaluate every deal and open findings.

Optional:

```powershell
docker compose exec api dealtrace ml train-iforest   # pricing outliers
docker compose exec api dealtrace ml train-xgb       # reviewer-confirm model
docker compose exec api dealtrace ml benchmark       # Accuracy page
.\scripts\dev.ps1 replay-demo    # new law arrives: drafts from the CARS Act text, then an FTC rule withdrawal
.\scripts\dev.ps1 tamper-demo    # change one stored event, show the broken hash, restore it
.\scripts\dev.ps1 tamper-pack    # change a stored evidence pack (Verify pack shows Mismatch); restore-pack undoes it
```

**Customer QR on a phone:** set `PUBLIC_BASE_URL` in `backend/.env` to `http://<this computer's Wi-Fi IP>:5173`,
restart the API, and start the web app with `.\scripts\dev.ps1 web-lan`. The phone must be on the same Wi-Fi.

### Demo sign-ins

The password is `DEMO_PASSWORD` in `backend/.env`.

| Email | Person | Role |
|---|---|---|
| `compliance@harborline.example` | Priya Shah | Compliance officer: decides findings, reviews rule versions |
| `fimanager@harborline.example` | Jordan Lee | F&I manager (San Jose only): pre-sign check, customer QR |
| `auditor@harborline.example` | Marcus Reed | Internal auditor: reads everything, verifies the audit log |
| `legal@harborline.example` | Dana Brooks | Legal reviewer: regulatory inbox, rule versions, law status (Law sources), legal notes on escalated findings |
| `admin@harborline.example` | Alex Morgan | Admin: synthetic jobs, benchmark, demo reset |

### Language model and offline demos

The review assistant, rule drafting from new law and threshold rationales use Groq (`GROQ_CHAT_MODEL`). Extra keys
from other Groq accounts can go in `GROQ_API_KEY_2` and `GROQ_API_KEY_3`; a rate-limited key rests while the next one
answers. When the model cannot answer, the app shows the error with Retry and never invents a substitute.

For a demo without network calls, set `LLM_CACHE_MODE=read`: answers come from `backend/data/llm_cache`, which already
holds the demo questions and the whole CARS Act replay. `.\scripts\dev.ps1 demo-warm` refills it.

## Checks

```powershell
.\scripts\dev.ps1 test   # backend ruff, mypy --strict and pytest (unit + Testcontainers integration),
                         # then frontend typecheck, lint, tests and build
```

On Linux, macOS or WSL: `make check`, `make types` (regenerates `frontend/src/types/api.gen.ts`), and
`cd frontend && npm run typecheck && npm run lint && npm test && npm run build`. CI runs the same checks on every push.

Current state: 536 backend tests and 163 frontend tests pass.

## Repository layout

| Path | What it is |
|---|---|
| `backend/app/` | Modular monolith: `events`, `finance`, `diff`, `rules`, `benefit`, `review`, `regwatch`, `assistant`, `ml`, `eval`, `presign`, `evidence`, `customer`, `audit`, `auth`, `tenancy`, `dms_sim`, `ui` |
| `backend/alembic/` | Database migrations (row-level security on every tenant table) |
| `backend/data/` | Rule cards (law and policy), scenarios, calibration, scoring weights, law text seed, answer cache |
| `backend/tests/` | Unit and integration tests |
| `frontend/` | The web app ([frontend/README.md](frontend/README.md)) |
| `docs/` | [Demo script](docs/DEMO_SCRIPT.md), [design decisions](docs/BACKEND_DECISIONS.md), [build status](docs/BACKEND_STATUS.md), [assistant prompt](docs/AGENT_PROMPT.md), [internal policy](docs/policies/DEALTRACE_POLICY_v1.md) |
| `scripts/dev.ps1`, `Makefile` | Developer commands for Windows and for Linux/macOS/WSL |

## Security notes

- `backend/.env` holds every secret and is git-ignored; `backend/.env.example` lists the names with empty values.
- The browser keeps the access token in memory only; the refresh token is an httpOnly cookie.
- Row-level security on every tenant table; the assistant uses a read-only database role.
- The public customer page stores only the SHA-256 of its token and shows initials, never full names. It comes in
  eight languages (English, Spanish, Chinese, Vietnamese, Korean, Tagalog, Hindi, Punjabi); staff send it by QR, the phone's own SMS app or WhatsApp (no SMS service, no key).

## Disclaimer

DealTrace is a hackathon project. It flags deals for human review and does not give legal advice. The rule cards
paraphrase and quote California law for illustration; check the official text before relying on any of it.
