# DealTrace

**An F&I compliance and fairness auditor that checks how a car deal got to its final contract, not only the contract itself.**

Built by **Team Codeies** for Tekion's *Tek-Qubit: Women of Impact 2026* (problem statement: F&I Compliance & Fairness Auditor).

> This is the web app for the DealTrace backend (`../backend`): every screen reads the API, and nothing runs on mock data. All deals, people and companies are synthetic and fictional. Law text is quoted from the official sources and is not legal advice.

---

## The problem

Finance and insurance (F&I) is where a dealership sells add-on products such as GAP, service contracts and tire-and-wheel plans, and sets the loan rate and term. Most compliance tools check only the final signed contract. By then the questions that matter are already hidden:

- Was a GAP waiver added *after* the buyer had agreed on a price?
- Was the term stretched so the monthly payment barely moved while products were added?
- Was the rate raised *after* credit was approved?
- Did anyone write down why?

## What DealTrace does

DealTrace audits the whole path of a deal:

1. **Records** every change (price, add-ons, APR, term, documents) as an immutable event in a SHA-256 hash chain.
2. **Compares** each deal version with the previous one (semantic diff).
3. **Checks** each version against the rules in force on the deal date (California CARS Act from 1 Oct 2026; Civil Code 2982.12 GAP rules).
4. **Tests benefit**: can each add-on actually help *this* buyer (loan-to-value, warranty overlap, existing coverage)?
5. **Ranks** findings by refund exposure and customer exposure.
6. **Assists** with a drafted case summary from a model with read-only tools (or a record-based fallback when no model key is set).
7. **Leaves the decision to a human reviewer** before the lender funds the deal.

Findings checked against California's CARS Act are labelled **"Potential violation – human review required"**. Findings checked against Harborline's internal best-practice policy, which is not law, are labelled **"Policy check – review recommended"** and carry a Policy badge.

## Features

| # | Feature | Where |
|---|---------|-------|
| 1 | Dashboard: open findings, high severity, refund exposure, decision time | `/` |
| 2 | Review queue with filters, saved views, bulk actions and CSV export | `/queue` |
| 3 | Deal timeline replay | `/deals/:id` (Timeline tab) |
| 4 | Version diff and forensics | Versions & diff tab |
| 5 | Customer outcome (benefit) simulator | Benefit checks tab |
| 6 | Rules engine with effective dates, versions and toggles | `/rules` |
| 7 | Blast radius: what a rule change would affect | `/rules/:id/blast-radius` |
| 8 | AI review assistant panel (streamed from the backend, cites the record) | Deal and finding pages |
| 9 | What-if branches: change terms and see payment impact | What-if tab |
| 10 | Dependency graph: what recalculates when a term changes | Dependency graph tab |
| 11 | Pricing dispersion: add-on prices against peers, outliers flagged | `/insights/pricing` |
| 12 | Synthetic data generator with ground truth | `/tools/synthetic` |
| 13 | Accuracy metrics: precision, recall, F1, confusion matrix | `/insights/accuracy` |
| 14 | Audit log with server-side hash-chain verification (audit log and every deal's event chain) | `/audit` |
| 15 | Live deal sandbox with one-click scenario presets | `/tools/sandbox` |
| 16 | Regulatory inbox: rule versions drafted from new law, with the cited text highlighted; approve, request changes or reject | `/inbox` |

Plus sign-in, settings, notifications and a command palette (**Ctrl/Cmd+K**) that searches deals, findings, rules and pages.

## Where things happen

| In the backend (`../backend`) | In this app |
|---|---|
| Event store with SHA-256 hash chains, projections, deal versions | Screens, filters, tables and charts |
| Rules engine (CARS Act law cards and the internal policy cards), effective dates, versions, impact replay | Sandbox form figures and version diff rows (`src/lib/finance.ts`, `src/lib/diff.ts`) |
| Findings, scoring, decisions and the audit log | Finding and event text, exposure per product |
| Review assistant (model with read-only tools, streamed as server-sent events) | Streaming panel that shows the model, or that the answer is a fallback |
| Synthetic DMS data, detector benchmark, pricing outliers | |

## Try it in two minutes

1. Start the backend (`make up`, `make migrate`, `make seed` from the repo root; see the root README), then `npm run dev`.
2. Sign in as **Priya Shah, Compliance Officer** (`priya.shah@harborline.example`; the password is `DEMO_PASSWORD` in `backend/.env`).
3. Open the **Review queue**, then a finding on the hero deal **DT-10482**, and walk its **Timeline**, **Versions & diff** and **Benefit checks** tabs.
4. Open **Ask the assistant** on the deal: tool steps, then the streamed summary with citations.
5. Open **Regulatory inbox** and review a rule version: the cited law text is highlighted.
6. Open **Audit log** and run **Verify hash chain**.

## Run locally

Requires Node 20 or newer and the backend on http://localhost:8000 (set `DEALTRACE_API_URL` to point the dev proxy elsewhere).

```bash
npm install
npm run dev        # http://localhost:5173, /api is proxied to the backend
```

| Script | What it does |
|---|---|
| `npm run dev` | Start the dev server |
| `npm run build` | Type-check and build for production |
| `npm run preview` | Serve the production build |
| `npm run typecheck` | TypeScript strict check |
| `npm run lint` | ESLint |
| `npm test` | Unit tests (Vitest) |

## Tech stack

React 18.3, TypeScript (strict), Vite, Tailwind CSS v4, shadcn/ui (Radix), Recharts, React Router v7, TanStack Query v5, TanStack Table v8, @xyflow/react (dependency graph), lucide-react, sonner, date-fns, IBM Plex Sans and Mono. Tests with Vitest.

## Project structure

```
src/
  app/            Shell, router, sidebar, command palette, notifications
  components/     Shared UI (shadcn) and common building blocks
  features/       One folder per feature: dashboard, queue, deals, rules,
                  agent, analytics, metrics, synthetic, sandbox, audit, settings
  lib/            api.ts (the API client), http.ts (transport, auth, SSE), finance, diff, exposure
  test/           Fixtures for unit tests only (a frozen copy of the old prototype seed)
  types/          Shared types; api.gen.ts is generated from the backend's OpenAPI document (`make types`)
docs/             DESIGN.md (design rules) and DATA.md (data model, hero deal)
```

All data access goes through `src/lib/api.ts`.

## Design principles

Calm, dense and data-first, in the spirit of Stripe, Linear and Sentry. Every screen has loading skeletons, empty states, error states with Retry and toasts after actions. Money is formatted as USD, dates in America/Los_Angeles, figures use tabular numbers, and the interface is keyboard navigable with visible focus rings. Full rules are in [docs/DESIGN.md](docs/DESIGN.md); the data model and the hero deal are in [docs/DATA.md](docs/DATA.md).

## Fictional names

The workspace is **Harborline Auto Group** (rooftops in San Jose, Fresno, Oakland, Sacramento and San Diego). Lenders are Pacific Crest Credit Union, Summit Auto Finance and Golden Bay Bank. Product providers are ShieldPoint (GAP), DriveCare (service contracts) and TreadSafe (tire and wheel). All people, companies and figures are fictional.

## Known limits

- The assistant needs `GROQ_API_KEY` in `backend/.env`; without it, or when Groq is over its limit, the panel shows the error with Retry.
- Synthetic-job scores are for that batch only, so they differ from the stored benchmark on the Accuracy page.
- Synthetic jobs, the benchmark and the demo reset need an admin (Alex Morgan in the demo).
- Law text is quoted for review and is not legal advice.

## Team

**Team Codeies**
