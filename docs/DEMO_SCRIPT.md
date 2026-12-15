# DealTrace demo script

For the person presenting DealTrace. It covers what to start, the order to click through, and the exact assistant
questions. The assistant and the CARS Act replay answer from the saved answer cache (`backend/data/llm_cache`), so the
demo needs no Groq calls. The numbers below were read from the running app on 2026-12-04; they come from the seeded
data, so a new seed gives the same hero deal (DT-10482) and may differ elsewhere.

## Before the demo (10 minutes)

1. Start Docker Desktop, then from `D:\dealtrace`:

   ```powershell
   .\scripts\dev.ps1 up      # the stack: postgres, redis, minio, jaeger, api, worker, beat
   .\scripts\dev.ps1 web     # the app on http://localhost:5173
   ```

2. In `backend/.env`, set `LLM_CACHE_MODE=readwrite` (cached questions answer at once with no Groq call; any other
   question still goes to Groq live) or `LLM_CACHE_MODE=read` (fully offline: only the questions below are answered,
   anything else shows an error with Retry). Then restart the backend: `docker compose up -d --force-recreate api worker beat`.
3. Check that every demo answer is in the cache (zero model calls):

   ```powershell
   docker compose exec -e LLM_CACHE_MODE=read api dealtrace demo warm --mode read
   # expected: 6 questions: 6 from the cache, 0 from Groq, 0 failed (mode read)
   ```

4. Sign in at http://localhost:5173 as `compliance@harborline.example` (Compliance Officer). The password is
   `DEMO_PASSWORD` in `backend/.env`.
5. Keep a PowerShell window open in `D:\dealtrace` for the terminal moments (replay, tamper, tamper-pack).
6. For the customer QR on a phone: the phone and this computer on the same Wi-Fi, `PUBLIC_BASE_URL` in
   `backend/.env` set to `http://<this computer's Wi-Fi IP>:5173` (it is `http://192.168.1.7:5173` now; check with
   `ipconfig` if the network changed, then `docker compose up -d --force-recreate api`), and the web app started with
   `.\scripts\dev.ps1 web-lan` instead of `web`. Windows may ask once to allow Node.js on private networks: allow it.
   Without a phone, **Open page** in the dialog shows the same page in the browser.

## The story in one line

Most tools check only the signed contract. DealTrace checks how the deal got there: every change is an immutable
event, each version is compared with the one before, checked against the rules in force on that date, and a person
decides before the lender funds.

## Flow (about 13 minutes)

### 1. Dashboard and review queue (1 min)

- **Dashboard** (`/`): open findings, exposure, trends.
- **Review queue** (`/queue`): 337 open findings, sorted by severity and exposure. DT-10482 is at the top.
- Point out the two labels: law-lane findings say "Potential violation – human review required", policy-lane findings
  say "Policy check – review recommended". DealTrace flags; a person decides.

### 2. The hero deal DT-10482 (4 min)

Open **Deals → DT-10482**. Three versions, five open findings, refund exposure $11,402.96 net (upper bound $27,324.88; "How it's counted" shows the pools), customer exposure $5,418.96.

| Finding | Lane | What happened |
|---|---|---|
| F-2292 (high) | policy | Add-on added after the terms were accepted or without consent |
| F-2293 (medium) | policy | Term extended to hide a higher total cost |
| F-2295 (medium) | policy | Service contract overlaps the factory warranty |
| F-2584 (medium) | law: CA CARS Act §1784.41(d) | Lower payment offered without the total-cost warning |
| F-2294 (low) | policy | Rate or term changed without a reason code |

Walk the tabs:

- **Timeline**: replay the deal event by event (price accepted, product menu, terms accepted, changes after).
- **Versions & diff**: the monthly payment goes 566.40 → 633.15 → 547.26; the last version's total of payments is
  39,402.96. The diff shows what changed between versions and why the lower payment costs more overall.
- **Benefit checks**: whether each add-on can actually benefit this buyer (the service contract overlaps the factory
  warranty).
- **What-if**: change APR, term or an add-on and see the payment and total recalculated.
- **Dependency graph**: which inputs drive which numbers.

### 2b. Before, at and after signing on DT-10482 (3 min)

Three buttons in the deal header, all on the same deal, none of them changes its numbers.

**Pre-sign check** (the guard that would have stopped this deal):

- Click **Pre-sign check**. The panel replays the menu as it was sent to the contract (72 months, GAP $900, service
  contract $2,400, a lower-payment comparison) as if the customer were accepting it now: **red**, 4 warnings, monthly
  payment $547.26, total of payments $39,402.96.
- The red one is CA CARS Act §1784.41(d), "Lower payment offered without the total-cost warning", with the exact quote,
  why it fires and the suggested fix. The three amber ones are policy checks (payment masking, warranty overlap, no
  reason code).
- Tick **Lower payments can cost more in total** under the disclosures: the panel re-checks and turns **amber** (the
  red warning is resolved; PRECHECK_RESOLVED is logged). Set the term to 60 months or untick the service contract to
  watch the amber ones change too. **Reset to the deal** brings the recorded menu back.
- Untick the disclosure again (red) and click **Accept terms**: it asks for an override reason (10+ characters). Give
  one; the toast says PRECHECK_OVERRIDDEN is in the audit chain. Nothing on the deal changes: it is a dry run, and the
  decision is recorded in the hash-chained audit log (open the deal's **Activity** tab).

**Export evidence pack**:

- Click **Export evidence pack**. The dialog shows the pack: ZIP SHA-256, chain head, Merkle root, retained until a date
  two years out (MinIO object lock). **Download ZIP** gives `evidence.pdf` (deal summary, findings with the law quoted
  and the rule version, the pre-sign warnings and the override you just made, the 25-event timeline with hashes, the
  Merkle proof), `manifest.json` and `SHA256SUMS`.
- Click **Verify pack** (or **Compliance → Verify pack**): **Verified**, six checks.
- In the terminal: `.\scripts\dev.ps1 tamper-pack` puts a changed copy on top of the locked original. **Verify again**:
  **Mismatch** (stored object and files fail; the locked original is still there). Then `.\scripts\dev.ps1 restore-pack`
  and **Verify again**: **Verified**.

**Customer QR**:

- Click **Customer QR**, then **Create customer link**. Scan the QR with a phone on the same Wi-Fi (see setup step 6),
  or click **Open page**. The page needs no sign-in and shows, in plain English: the vehicle, each add-on with its price
  and "Optional – not required", the cash price $34,000.00, APR 7.90%, 72 payments of $547.26, total $39,402.96, the
  3-day cancellation notice (this car is new, so it explains why it does not apply) and the dealer. The customer appears
  as M.A.; no findings, buy rate, markup, staff notes or full names.
- Back in the dialog, **Turn off** the link and reload the phone: "This link has expired or was turned off".

### 3. Review assistant on DT-10482 (2 min)

Click **Ask assistant**. Say that the assistant only drafts: it reads the deal through read-only tools, cites evidence,
and never decides a finding. Ask, in this order:

1. `Write the case summary for this deal.` (the panel's case summary)
2. `Why is the service contract flagged?`
3. `What is the refund exposure?`
4. `What should I do?`

Questions 2 to 4 are the panel's suggested-question chips, so you can click them instead of typing.

Optional, on two more deals near the top of the queue (open the deal, then **Ask assistant**):

5. DT-20142: `Write the case summary for this deal.` (an add-on added after the terms were accepted; one finding)
6. DT-20033: `Write the case summary for this deal.` (APR raised after the terms were accepted; two findings)

These six are the questions in `backend/data/demo_questions.json`; any other question needs Groq (readwrite mode) or
shows an error (read mode). The assistant never makes up a substitute answer.

### 4. Rules with effective dates and blast radius (1 min)

- **Rules** (`/rules`): 17 active rule cards, 9 law and 8 policy. Each law card quotes the official text (shown as an
  illustrative summary, not legal advice) and has an effective date; the CARS Act cards take effect 2026-10-01.
- Open a rule's **blast radius**: which deals it fires on and the exposure, before anyone approves a change.

### 5. New law arrives: AI drafts, people decide (2 min)

In the terminal:

```powershell
.\scripts\dev.ps1 replay-demo
```

It replays the CARS Act (Civ. Code 1784.20-1784.44): 47 subdivisions are queued and drafted into rule cards from the
answer cache (offline), then the FTC CARS Rule withdrawal. Expected lines:

```text
ca_cars_act: 47 sections queued
ca_cars_act: ... sections processed; new AI drafts: none ...
Approving it answers: Cannot activate: cited document is withdrawn.
```

"new AI drafts: none" is expected: every draft from this law text was already reviewed. Then open the
**Regulatory inbox** (`/inbox`), tab **Rejected AI draft**:

- drafts the system closed itself: `auto:quote_mismatch` (a quote not found in the law text) and `auto:needs_new_check`
  (the deal data cannot show the duty);
- drafts a reviewer rejected with a reason, for example "Duplicates active gold card CA.CARS.LOWER_PAYMENT_WARNING".

The point: AI never activates a rule. Every quote is checked word for word against the official text, every draft runs
its own test deals and an impact replay over all 2,050 deals, and a person approves (never the person who drafted
or edited it). A rule citing a withdrawn law cannot be activated at all.

### 6. Tamper evidence (1 min)

```powershell
.\scripts\dev.ps1 tamper-demo
```

Expected:

```text
Changing DT-10482 event 5 (PRICE_ACCEPTED) field vehicle_price as a superuser would.
Verify: broken; first broken seq 5 (event content does not match its hash)
Original payload restored. Verify: verified, 25 events checked.
```

Then **Audit log** (`/audit`) → **Verify hash chain**: the audit log verifies (every decision, approval and rejection
is in it, hash-chained), and all 2,050 deal chains check out.

### 7. If there is time

- **Pricing dispersion** (`/insights/pricing`): add-on prices compared across rooftops; outliers flagged.
- **Accuracy** (`/insights/accuracy`): the detectors against the planted answer key (synthetic benchmark).
- **Synthetic data** (`/tools/synthetic`) and **Live deal sandbox** (`/tools/sandbox`).
- **Ctrl+K** command palette, **Settings** (the model, and how many Groq keys are set and which is in use).

## If something goes wrong

| Symptom | Fix |
|---|---|
| The assistant shows an error with Retry | Check `LLM_CACHE_MODE` in `backend/.env` (step 2) and that the question is one of the six above, typed exactly. |
| `replay-demo` stops with "No cached answer" | Run it once with `LLM_CACHE_MODE=readwrite` (`.\scripts\dev.ps1 demo-warm`), then again. |
| The app does not load | `.\scripts\dev.ps1 ps`; restart with `.\scripts\dev.ps1 up` and `.\scripts\dev.ps1 web`. |
| The phone cannot open the QR link | Same Wi-Fi? `PUBLIC_BASE_URL` = this computer's current IP (step 6)? Web app started with `web-lan`? Windows firewall allowed Node.js? |
| Verify pack still says Mismatch | `.\scripts\dev.ps1 restore-pack`, then **Verify again**. |
| Export evidence pack fails with a storage error | The evidence bucket is created by minio-init: `docker compose up -d minio-init`, then try again. |
| A number looks different | `docker compose exec api dealtrace verify --deal DT-10482` (the hash chain), and re-check the hero's versions tab. |
