import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, clearReferenceCache, toDeal, toEvents } from '@/lib/api'
import { setAccessToken, withQuery } from '@/lib/http'
import type * as G from '@/types/api.gen'

/* A fake DealTrace API: each route answers a method and path; every request is recorded. */

type Handler = (req: { url: URL; method: string; body: unknown; headers: Record<string, string> }) => Response | object | null
const calls: { method: string; path: string; search: string; body: unknown; auth: string | undefined }[] = []
let routes: Record<string, Handler> = {}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function install(r: Record<string, Handler>) {
  routes = r
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init: RequestInit = {}) => {
      const url = new URL(input, 'http://localhost')
      const method = init.method ?? 'GET'
      const headers = (init.headers ?? {}) as Record<string, string>
      const body = typeof init.body === 'string' ? (JSON.parse(init.body) as unknown) : undefined
      calls.push({ method, path: url.pathname, search: url.search, body, auth: headers.Authorization })
      const handler = routes[`${method} ${url.pathname}`]
      if (!handler) return json({ error: { code: 'not_found', message: `No route ${method} ${url.pathname}` } }, 404)
      const out = handler({ url, method, body, headers })
      return out instanceof Response ? out : out === null ? new Response(null, { status: 204 }) : json(out)
    }),
  )
}

const USERS = [{ id: 'u-priya', name: 'Priya Shah', role: 'Compliance Officer', email: 'compliance@harborline.example', initials: 'PS' }]
const DEALERS: G.DealerOut[] = [{ id: 'd-sj', name: 'Harborline Motors San Jose', city: 'San Jose', state: 'CA', group: 'Harborline Auto Group' }]
const LENDERS = [{ id: 'PCCU', name: 'Pacific Crest Credit Union' }]

function dealOut(over: Partial<G.DealOut> = {}): G.DealOut {
  return {
    id: 'DT-10482',
    dealer_id: 'd-sj',
    customer_display: 'M. R.',
    vehicle: { year: 2026, make: 'Toyota', model: 'RAV4', trim: 'XLE', vin: '2T3P1RFV8SC000001', condition: 'new', msrp: 36000, factory_warranty_months: 36, factory_warranty_miles: 36000 },
    lender_id: 'PCCU',
    deal_date: '2026-10-20T17:00:00Z',
    status: 'In review',
    fi_manager_id: 'FM-02',
    salesperson_id: 'SP-05',
    versions: [
      { version: 1, created_at: '2026-10-20T17:10:00Z', actor_id: 'SP-05', reason: null, vehicle_price: 34000, down_payment: 3000, trade_in_value: null, trade_in_payoff: null, amount_financed: 31000, apr: 7.9, term_months: 60, monthly_payment: 627.1, total_of_payments: 37626, products: [], label: 'Price agreed' },
      {
        version: 2,
        created_at: '2026-10-20T17:40:00Z',
        actor_id: 'FM-02',
        reason: null,
        vehicle_price: 34000,
        down_payment: 3000,
        trade_in_value: null,
        trade_in_payoff: null,
        amount_financed: 31900,
        apr: 7.9,
        term_months: 60,
        monthly_payment: 645.3,
        total_of_payments: 38718,
        products: [{ code: 'GAP', name: 'GAP waiver', provider_id: 'ShieldPoint', price: 900, term_months: null, max_miles: null }],
        label: 'Products changed',
      },
    ],
    current_version: 2,
    risk_score: 100,
    refund_exposure: 900,
    customer_exposure: 1092,
    open_findings: 4,
    ...over,
  }
}

function findingOut(over: Partial<G.FindingOut> = {}): G.FindingOut {
  return {
    id: 'F-2291',
    deal_id: 'DT-10482',
    type: 'LATE_ADD_ON',
    rule_key: 'DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED',
    title: 'Add-on added after terms were accepted',
    explanation: null,
    severity: 'high',
    status: 'Open',
    backend_status: 'open',
    detected_at: '2026-10-20T17:41:00Z',
    version_from: 1,
    version_to: 2,
    rule_id: 'DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED',
    evidence: [{ label: 'Added', value: 'GAP waiver, $900.00', event_id: null }],
    uncertainty: 0.1,
    refund_exposure: 900,
    customer_exposure: 900,
    assignee_id: null,
    lane: 'policy',
    label: 'Policy check – review recommended',
    priority_score: 100,
    score_breakdown: null,
    ...over,
  }
}

function event(seq: number, event_type: string, type: string, payload: Record<string, unknown>, extra: Partial<G.DealEventOut> = {}): G.DealEventOut {
  return { id: `e${seq}`, deal_id: 'DT-10482', seq, type, event_type, field: null, old_value: null, new_value: null, actor_id: 'FM-02', reason: null, timestamp: '2026-10-20T17:00:00Z', version_after: 1, hash: `h${seq}`, prev_hash: `h${seq - 1}`, payload, ...extra }
}

beforeEach(() => {
  calls.length = 0
  clearReferenceCache()
  setAccessToken('token-1')
})

afterEach(() => {
  vi.unstubAllGlobals()
  setAccessToken(null)
})

describe('transport', () => {
  it('sends the access token and repeats array query values', async () => {
    install({ 'GET /api/v1/findings': () => ({ items: [], total: 0, page: 1, page_size: 25, counts: { all: 0, open: 0, in_review: 0, escalated: 0, resolved: 0, dismissed: 0 } }) })
    await api.listFindings({ status: 'open', type: ['LATE_ADD_ON', 'PAYMENT_MASKING'], q: '  DT-10482 ' }, { field: 'refund_exposure', direction: 'asc' }, 2, 50)
    const c = calls[0]!
    expect(c.auth).toBe('Bearer token-1')
    const q = new URLSearchParams(c.search)
    expect(q.get('status')).toBe('open')
    expect(q.getAll('type')).toEqual(['LATE_ADD_ON', 'PAYMENT_MASKING'])
    expect(q.get('q')).toBe('DT-10482')
    expect([q.get('sort'), q.get('direction'), q.get('page'), q.get('page_size')]).toEqual(['refund_exposure', 'asc', '2', '50'])
  })

  it('leaves out empty query values', () => {
    expect(withQuery('/x', { a: undefined, b: null, c: '', d: 0, e: false })).toBe('/x?d=0&e=false')
    expect(withQuery('/x')).toBe('/x')
  })

  it('refreshes the token once on a 401 and retries the request', async () => {
    let first = true
    install({
      'GET /api/v1/me': ({ headers }) => {
        if (first) {
          first = false
          return json({ error: { code: 'unauthorized', message: 'Token expired.' } }, 401)
        }
        expect(headers.Authorization).toBe('Bearer token-2')
        return USERS[0]!
      },
      'POST /api/v1/auth/refresh': () => ({ access_token: 'token-2', expires_in: 900, expires_at: '2026-12-02T10:00:00Z', user: { ...USERS[0], roles: ['compliance_officer'] } }),
    })
    await expect(api.me()).resolves.toMatchObject({ name: 'Priya Shah' })
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(['GET /api/v1/me', 'POST /api/v1/auth/refresh', 'GET /api/v1/me'])
  })

  it('turns API errors into ApiError with the server message and a code', async () => {
    install({
      'GET /api/v1/findings/F-9': () => json({ error: { code: 'not_found', message: 'Finding F-9 was not found.' } }, 404),
      'POST /api/v1/findings/F-1/decision': () => json({ error: { code: 'invalid_transition', message: 'F-1 is already dismissed.' } }, 409),
    })
    await expect(api.getFinding('F-9')).rejects.toMatchObject({ name: 'ApiError', code: 'NOT_FOUND', status: 404, message: 'Finding F-9 was not found.' })
    await expect(api.saveDecision({ finding_id: 'F-1', action: 'approve', note: 'ok' })).rejects.toMatchObject({ code: 'CONFLICT' })
  })

  it('says so when the backend cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))))
    const err = await api.notifications().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ code: 'NETWORK' })
  })
})

describe('shapes', () => {
  it('fills missing deal figures and keeps nulls where nothing is known', () => {
    const d = toDeal(dealOut({ lender_id: null, vehicle: { ...dealOut().vehicle, trim: null, msrp: null } }))
    expect(d.lender_id).toBeNull()
    expect(d.vehicle.trim).toBe('')
    expect(d.vehicle.msrp).toBe(0)
    expect(d.versions[0]?.trade_in_value).toBe(0)
    expect(d.versions[1]?.products[0]).toEqual({ code: 'GAP', name: 'GAP waiver', provider_id: 'ShieldPoint', price: 900, term_months: 0 })
  })

  it('maps catalog events to timeline events, with product codes and the approved rate', () => {
    const out = toEvents([
      event(1, 'DEAL_CREATED', 'DEAL_CREATED', { deal_number: 'DT-10482' }),
      event(2, 'LENDER_DECISION', 'CREDIT_APPROVED', { decision: 'approved', buy_rate: '5.900' }, { new_value: 'approved' }),
      event(3, 'PRODUCT_ADDED', 'PRODUCT_ADDED', { product_id: 'P-1', product_type: 'APPEARANCE', price: '600.00' }, { field: 'product:PAINT_FABRIC', new_value: '600.00' }),
      event(4, 'PRODUCT_REMOVED', 'PRODUCT_REMOVED', { product_id: 'P-1', reason_code: null }, { old_value: 'P-1' }),
      event(5, 'FEE_CHANGED', 'PRICE_CHANGED', { fee_code: 'doc_fee', from: '85.00', to: '95.00' }),
    ])
    expect(out.map((e) => e.type)).toEqual(['OTHER', 'CREDIT_APPROVED', 'PRODUCT_ADDED', 'PRODUCT_REMOVED', 'OTHER'])
    expect(out[1]?.new_value).toBe('5.900')
    expect(out[2]?.new_value).toBe('PAINT_FABRIC')
    expect(out[3]).toMatchObject({ old_value: null, new_value: 'PAINT_FABRIC' })
    expect(out[4]?.event_type).toBe('FEE_CHANGED')
  })
})

describe('deals and findings', () => {
  it('builds the deal page from the deal, rooftops, lenders and people; staff without a login show their DMS reference', async () => {
    install({
      'GET /api/v1/deals/DT-10482': () => dealOut(),
      'GET /api/v1/dealers': () => DEALERS,
      'GET /api/v1/lenders': () => LENDERS,
      'GET /api/v1/users': () => USERS,
    })
    const detail = await api.getDeal('DT-10482')
    expect(detail.dealer.name).toBe('Harborline Motors San Jose')
    expect(detail.lender?.name).toBe('Pacific Crest Credit Union')
    expect(detail.fi_manager).toMatchObject({ id: 'FM-02', name: 'FM-02', role: 'F&I Manager' })
    // the reference lists are read once per session
    await api.getDeal('DT-10482')
    expect(calls.filter((c) => c.path === '/api/v1/dealers')).toHaveLength(1)
  })

  it('reads a finding with no assignee and orders decisions newest first', async () => {
    install({
      'GET /api/v1/findings/F-2291': () => ({
        finding: findingOut(),
        deal: dealOut(),
        dealer: DEALERS[0],
        assignee: null,
        rule: null,
        decisions: [
          { finding_id: 'F-2291', action: 'escalate', decision: 'escalated', reason_code: null, note: 'a', actor_id: 'u-priya', timestamp: '2026-10-21T10:00:00Z' },
          { finding_id: 'F-2291', action: 'remediated', decision: 'remediated', reason_code: null, note: '', actor_id: 'system', timestamp: '2026-10-22T10:00:00Z' },
        ],
      }),
    })
    const d = await api.getFinding('F-2291')
    expect(d.assignee).toBeNull()
    expect(d.finding.assignee_id).toBeNull()
    expect(d.finding.evidence[0]).toEqual({ label: 'Added', value: 'GAP waiver, $900.00' })
    expect(d.decisions.map((x) => x.action)).toEqual(['remediated', 'escalate'])
  })

  it('asks for a note before dismissing or escalating, without calling the API', async () => {
    install({})
    await expect(api.saveDecision({ finding_id: 'F-2291', action: 'dismiss', note: '  ' })).rejects.toMatchObject({ code: 'VALIDATION' })
    expect(calls).toHaveLength(0)
  })

  it('sends who an escalation goes to, and reads it back on the decision', async () => {
    const decision = { finding_id: 'F-2291', action: 'escalate', decision: 'escalated', reason_code: null, note: 'Check the warning', actor_id: 'u-priya', timestamp: '2026-12-06T12:07:53Z', escalated_to: 'u-dana' }
    install({
      'POST /api/v1/findings/F-2291/decision': () => ({
        finding: findingOut({ status: 'Escalated', backend_status: 'escalated', assignee_id: 'u-dana' }),
        decision,
        audit_event: { id: 'a1', timestamp: decision.timestamp, actor_id: 'u-priya', action: 'Decision recorded: escalate', entity: 'finding', entity_id: 'F-2291', hash: 'h1', prev_hash: 'h0' },
      }),
    })
    const r = await api.saveDecision({ finding_id: 'F-2291', action: 'escalate', note: ' Check the warning ', escalate_to: 'u-dana' })
    expect(calls[0]?.body).toEqual({ action: 'escalate', note: 'Check the warning', escalate_to: 'u-dana' })
    expect(r.finding).toMatchObject({ status: 'Escalated', assignee_id: 'u-dana' })
    expect(r.decision).toMatchObject({ action: 'escalate', note: 'Check the warning', escalated_to: 'u-dana' })
  })

  it('names a reviewer only on an escalation', async () => {
    install({ 'POST /api/v1/findings/F-2291/decision': () => ({ finding: findingOut(), decision: { finding_id: 'F-2291', action: 'approve', decision: 'accepted', reason_code: null, note: 'ok', actor_id: 'u-priya', timestamp: '2026-12-06T12:07:53Z' }, audit_event: { id: 'a1', timestamp: '2026-12-06T12:07:53Z', actor_id: 'u-priya', action: 'x', entity: 'finding', entity_id: 'F-2291', hash: 'h1', prev_hash: 'h0' } }) })
    const r = await api.saveDecision({ finding_id: 'F-2291', action: 'approve', note: 'ok', escalate_to: 'u-dana' })
    expect(calls[0]?.body).toEqual({ action: 'approve', note: 'ok' })
    expect(r.decision.escalated_to).toBeUndefined()
  })

  it('sends what-if parameters in the API names', async () => {
    install({ 'POST /api/v1/deals/DT-10482/what-if': ({ body }) => ({ echoed: body }) })
    await api.whatIf('DT-10482', { removeProducts: ['GAP'], termMonths: 60 }, 3)
    expect(calls[0]?.body).toEqual({ remove_products: ['GAP'], term_months: 60, apr: null, version: 3 })
  })
})

describe('rules', () => {
  it('needs a reason to pause a rule and sends it', async () => {
    install({ 'PATCH /api/v1/rules/DT.POLICY.PAYMENT_MASKING': ({ body }) => ({ id: 'DT.POLICY.PAYMENT_MASKING', name: 'x', description: '', jurisdiction: 'POLICY', source: '', category: '', effective_from: '2026-09-01', effective_to: null, recorded_at: '2026-09-01', version: 'v1', severity: 'medium', status: 'Active', enabled: (body as { enabled: boolean }).enabled, lane: 'policy', label: '' }) })
    await expect(api.toggleRule('DT.POLICY.PAYMENT_MASKING', false, 'x')).rejects.toMatchObject({ code: 'VALIDATION' })
    const r = await api.toggleRule('DT.POLICY.PAYMENT_MASKING', false, 'Testing with the lender this week')
    expect(r.enabled).toBe(false)
    expect(r).not.toHaveProperty('effective_to')
    expect(calls[0]?.body).toEqual({ enabled: false, reason: 'Testing with the lender this week' })
  })

  it('lists rule versions newest first with their status and origin in a sentence', async () => {
    const v = (n: number, status: string, origin: string): G.RuleVersionOut => ({ id: `v${n}`, rule_id: 'r', rule_key: 'CA.CARS.LOWER_PAYMENT_WARNING', version_no: n, status, origin, effective_from: '2026-10-01', effective_to: null, created_by: 'u-priya', approved_by: n === 1 ? 'u-dana' : null, approved_at: n === 1 ? '2026-10-02T10:00:00Z' : null, rejected_reason: null, card: {}, citations: [], tests: [], validation: [] })
    install({ 'GET /api/v1/rules/CA.CARS.LOWER_PAYMENT_WARNING/versions': () => [v(1, 'active', 'gold'), v(2, 'draft', 'ai_draft')] })
    const out = await api.getRuleVersions('CA.CARS.LOWER_PAYMENT_WARNING')
    expect(out.map((x) => x.version)).toEqual(['v2', 'v1'])
    expect(out[0]).toMatchObject({ change: 'Draft (AI draft), effective 2026-10-01.', actor_id: 'u-priya' })
    expect(out[1]).toMatchObject({ change: 'Active (reviewed card), effective 2026-10-01.', actor_id: 'u-dana', recorded_at: '2026-10-02T10:00:00Z' })
  })

  it('words the impact check and marks a threshold change as an estimate', async () => {
    const rule = { id: 'R', name: 'x', description: '', jurisdiction: 'US-CA', source: '', category: '', effective_from: '2026-10-01', effective_to: null, recorded_at: '', version: 'v1', severity: 'high', status: 'Active', enabled: true, lane: 'law', label: '' }
    install({
      'GET /api/v1/rules/R': () => rule,
      'POST /api/v1/rules/R/impact-check': ({ body }) => ({ rule_id: 'R', change: body, change_summary: '', latest_change: 'v1', affected_deals: 3, affected_dealers: 1, estimated_refund_exposure: 10, by_rooftop: [], sample_deals: [], scanned_deals: 40, basis: (body as { type: string }).type === 'threshold' ? 'estimate' : 'replay', run_finished_at: null }),
    })
    const a = await api.runImpactCheck('R', { type: 'disable' })
    expect(a.change_summary).toBe('Rule disabled: it stops flagging deals until it is enabled again.')
    const b = await api.runImpactCheck('R', { type: 'threshold', threshold_pct: 10 })
    expect(b.change_summary).toBe('Threshold made 10% stricter. Estimated from the latest replay.')
  })
})

describe('accuracy, synthetic jobs and notifications', () => {
  it('adds the F1 history of earlier benchmarks, oldest first', async () => {
    install({
      'GET /api/v1/metrics/accuracy': () => ({ dataset: 'synthetic_v1', overall: { precision: 0.9, recall: 0.95, f1: 0.92 }, per_detector: [], confusion_matrix: { tp: 9, fp: 1, fn: 0, tn: 90 }, evaluated_at: '2026-11-02T00:00:00Z' }),
      'GET /api/v1/eval/runs': () => [
        { id: '2', kind: 'detector_benchmark', dataset_label: 'synthetic_v1', metrics: { overall: { f1: 0.92 } }, created_at: '2026-11-02T00:00:00Z' },
        { id: '1', kind: 'detector_benchmark', dataset_label: 'synthetic_v1', metrics: { overall: { f1: 0.81 } }, created_at: '2026-11-01T00:00:00Z' },
      ],
    })
    const m = await api.getAccuracy()
    expect(m.history.map((h) => h.f1)).toEqual([0.81, 0.92])
    expect(m.confusion_matrix).toEqual({ tp: 9, fp: 1, fn: 0, tn: 90 })
  })

  it('shows a finished job result and a failed job with its error', async () => {
    const base = { created_at: '2026-12-02T10:00:00Z', params: { deal_count: 300, seed: 42 }, progress: 100, stage: 'done' }
    install({
      'GET /api/v1/synthetic/jobs/ok': () => ({ ...base, id: 'ok', status: 'completed', error: null, result: { deals_generated: 300, issues_injected: 30, issues_detected: 33, true_positives: 29, false_positives: 4, false_negatives: 1, precision: 0.88, recall: 0.97, f1: 0.92, per_detector: [], actual: { products_per_deal: 1.5, vsc_rate: 0.44, gap_rate: 0.4, issue_rate: 0.1 } } }),
      'GET /api/v1/synthetic/jobs/bad': () => ({ ...base, id: 'bad', status: 'failed', stage: 'failed', error: 'IngestError: boom', result: null }),
    })
    const ok = await api.getSyntheticJob('ok')
    expect(ok.result).toMatchObject({ true_positives: 29, f1: 0.92 })
    expect(ok.params).toMatchObject({ deal_count: 300, seed: 42, vsc_rate: 0.45 })
    const bad = await api.getSyntheticJob('bad')
    expect(bad).toMatchObject({ status: 'failed', error: 'IngestError: boom', result: null })
  })

  it('marks every notification read with one call, or the given ones one by one', async () => {
    install({
      'POST /api/v1/notifications/read-all': () => ({ updated: 2 }),
      'PATCH /api/v1/notifications/n1': () => ({}),
      'GET /api/v1/notifications': () => [],
    })
    await api.markRead()
    await api.markRead(['n1'])
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(['POST /api/v1/notifications/read-all', 'GET /api/v1/notifications', 'PATCH /api/v1/notifications/n1', 'GET /api/v1/notifications'])
  })
})

describe('assistant stream', () => {
  it('reads server-sent events split across chunks, then the saved thread', async () => {
    const text = [
      'event: tool\ndata: {"name":"get_findings","label":"Reading findings"}\n\n',
      'event: token\ndata: {"text":"Two open "}\n\nevent: tok',
      'en\ndata: {"text":"findings."}\n\n',
      'event: done\ndata: {"model":"openai/gpt-oss-120b","latency_ms":1400,"tools_used":["get_findings"],"source":"live"}\n\n',
      'event: saved\ndata: {"thread_id":"t-1"}\n\n',
    ]
    install({
      'POST /api/v1/deals/DT-10482/assistant/messages': () =>
        new Response(
          new ReadableStream({
            start(c) {
              for (const t of text) c.enqueue(new TextEncoder().encode(t))
              c.close()
            },
          }),
          { headers: { 'Content-Type': 'text/event-stream' } },
        ),
    })
    const events: unknown[] = []
    await api.streamAssistant('DT-10482', 'What should I do?', 't-0', (e) => events.push(e))
    expect(calls[0]?.body).toEqual({ message: 'What should I do?', thread_id: 't-0' })
    expect(events).toEqual([
      { type: 'tool', name: 'get_findings', label: 'Reading findings' },
      { type: 'token', text: 'Two open ' },
      { type: 'token', text: 'findings.' },
      { type: 'done', model: 'openai/gpt-oss-120b', latency_ms: 1400, tools_used: ['get_findings'], source: 'live' },
      { type: 'saved', thread_id: 't-1' },
    ])
  })

  it('rejects with the server message when Groq cannot answer', async () => {
    install({
      'POST /api/v1/deals/DT-10482/agent-summary': () =>
        new Response('event: error\ndata: {"message":"Groq could not answer: 429 rate_limit_exceeded"}\n\n', {
          headers: { 'Content-Type': 'text/event-stream' },
        }),
    })
    const seen: unknown[] = []
    await expect(api.streamAssistant('DT-10482', null, null, (e) => seen.push(e))).rejects.toMatchObject({
      message: 'Groq could not answer: 429 rate_limit_exceeded',
    })
    expect(seen).toEqual([])
  })

  it('asks for the case summary when there is no question', async () => {
    install({ 'POST /api/v1/deals/DT-10482/agent-summary': () => new Response('', { headers: { 'Content-Type': 'text/event-stream' } }) })
    await api.streamAssistant('DT-10482', null, null, () => undefined)
    expect(calls[0]).toMatchObject({ path: '/api/v1/deals/DT-10482/agent-summary', body: {} })
  })
})
