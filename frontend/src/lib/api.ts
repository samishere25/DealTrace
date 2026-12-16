/**
 * The DealTrace API client. The only way screens read or change data: every function calls the backend under
 * /api/v1 (src/lib/http.ts) and turns the generated API types (src/types/api.gen.ts) into the screens' types.
 */
import { PRODUCT_CODE_OF_TYPE } from '@/lib/catalog'
import { describeChange } from '@/lib/impact'
import { ruleStage } from '@/lib/ruleStage'
import { ApiError, del, get, getBlob, getStream, patch, post, postForm, postStream, type Query } from '@/lib/http'
import type * as G from '@/types/api.gen'
import type {
  ActivityItem,
  AppNotification,
  AssignFindingsResult,
  AuditEvent,
  AuditFacets,
  AuditFilters,
  AuditItem,
  BenefitCheck,
  BlastRadius,
  Branch,
  ChainVerification,
  ConversationCheck,
  ConversationSummary,
  DashboardRange,
  DashboardSummary,
  Deal,
  DealDetail,
  DealEvent,
  DealFilters,
  DealList,
  DealSortField,
  DealVersion,
  Dealer,
  Decision,
  DecisionAction,
  DependencyGraph,
  EventType,
  Finding,
  FindingDetail,
  FindingFilters,
  FindingLabel,
  FindingList,
  FindingListItem,
  FindingSortField,
  FindingType,
  ImpactChange,
  ImpactResult,
  Lender,
  Metrics,
  Paginated,
  PricingDispersion,
  PricingFilters,
  Product,
  ProductCode,
  Provider,
  Rule,
  RulebookTimeline,
  RuleFilters,
  RuleVersion,
  SandboxInput,
  SandboxResult,
  SaveDecisionInput,
  SaveDecisionResult,
  SearchResult,
  Sort,
  SyntheticJob,
  SyntheticJobParams,
  SyntheticJobResult,
  TimeMachineInput,
  TimeMachineResult,
  User,
  VersionDiff,
  WhatIfParams,
  WhatIfResult,
} from '@/types'

export { ApiError } from '@/lib/http'
export type { ApiErrorCode } from '@/lib/http'

export const DEFAULT_PAGE_SIZE = 25

export const DECISION_LABELS: Record<DecisionAction, string> = {
  approve: 'Approve',
  fix_before_funding: 'Fix before funding',
  escalate: 'Escalate',
  dismiss: 'Dismiss',
}

/* ------------------------------------------------------------------ */
/* Reference data (cached for the session)                             */
/* ------------------------------------------------------------------ */

const cache = new Map<string, Promise<unknown>>()

function cached<T>(key: string, load: () => Promise<T>): Promise<T> {
  let hit = cache.get(key) as Promise<T> | undefined
  if (!hit) {
    hit = load()
    cache.set(key, hit)
    hit.catch(() => cache.delete(key))
  }
  return hit
}

/** Forgets cached people, rooftops and lenders (sign-out, demo reset). */
export function clearReferenceCache(): void {
  cache.clear()
}

const usersCached = () => cached('users', () => get<User[]>('/users'))
const dealersCached = () => cached('dealers', () => get<G.DealerOut[]>('/dealers').then((ds) => ds.map(toDealer)))
const lendersCached = () => cached('lenders', () => get<Lender[]>('/lenders'))

/* ------------------------------------------------------------------ */
/* Shapes: API types to screen types                                   */
/* ------------------------------------------------------------------ */

function toDealer(d: G.DealerOut): Dealer {
  return { id: d.id, name: d.name, city: d.city, state: d.state as Dealer['state'], group: d.group as Dealer['group'] }
}

function toProduct(p: G.ProductOut): Product {
  return {
    code: p.code as ProductCode,
    name: p.name,
    provider_id: p.provider_id,
    price: p.price,
    term_months: p.term_months ?? 0,
    ...(p.max_miles ? { max_miles: p.max_miles } : {}),
  }
}

function toVersion(v: G.DealVersionOut): DealVersion {
  return {
    version: v.version,
    created_at: v.created_at,
    actor_id: v.actor_id,
    reason: v.reason,
    vehicle_price: v.vehicle_price ?? 0,
    down_payment: v.down_payment ?? 0,
    trade_in_value: v.trade_in_value ?? 0,
    trade_in_payoff: v.trade_in_payoff ?? 0,
    amount_financed: v.amount_financed ?? 0,
    apr: v.apr ?? 0,
    term_months: v.term_months ?? 0,
    monthly_payment: v.monthly_payment ?? 0,
    total_of_payments: v.total_of_payments ?? 0,
    products: v.products.map(toProduct),
    label: v.label,
  }
}

export function toDeal(d: G.DealOut): Deal {
  const v = d.vehicle
  return {
    id: d.id,
    dealer_id: d.dealer_id,
    customer_display: d.customer_display,
    vehicle: {
      year: v.year ?? 0,
      make: v.make ?? '',
      model: v.model ?? '',
      trim: v.trim ?? '',
      vin: v.vin ?? '',
      condition: v.condition ?? 'used',
      msrp: v.msrp ?? 0,
      factory_warranty_months: v.factory_warranty_months ?? 0,
      factory_warranty_miles: v.factory_warranty_miles ?? 0,
    },
    lender_id: d.lender_id,
    deal_date: d.deal_date,
    status: d.status,
    fi_manager_id: d.fi_manager_id,
    salesperson_id: d.salesperson_id,
    versions: d.versions.map(toVersion),
    current_version: d.current_version,
    risk_score: d.risk_score,
    refund_exposure: d.refund_exposure,
    net_refund_exposure: d.net_refund_exposure ?? d.refund_exposure,
    exposure_pools: d.exposure_pools ?? [],
    customer_exposure: d.customer_exposure,
    open_findings: d.open_findings,
  }
}

export function toFinding(f: G.FindingOut): Finding {
  return {
    id: f.id,
    deal_id: f.deal_id,
    type: f.type as FindingType,
    title: f.title,
    severity: f.severity,
    status: f.status,
    detected_at: f.detected_at,
    version_from: f.version_from,
    version_to: f.version_to,
    ...(f.rule_id ? { rule_id: f.rule_id } : {}),
    evidence: f.evidence.map((e) => ({ label: e.label, value: e.value, ...(e.event_id ? { event_id: e.event_id } : {}) })),
    uncertainty: f.uncertainty,
    refund_exposure: f.refund_exposure,
    customer_exposure: f.customer_exposure,
    assignee_id: f.assignee_id,
    lane: f.lane,
    label: f.label as FindingLabel,
  }
}

function toListItem(f: G.FindingListItem): FindingListItem {
  return {
    ...toFinding(f),
    dealer_id: f.dealer_id,
    dealer_name: f.dealer_name,
    customer_display: f.customer_display,
    vehicle_label: f.vehicle_label,
    deal_status: f.deal_status as FindingListItem['deal_status'],
  }
}

function toRule(r: G.RuleOut): Rule {
  return {
    id: r.id,
    name: r.name,
    description: r.description,
    jurisdiction: r.jurisdiction,
    source: r.source,
    category: r.category,
    effective_from: r.effective_from,
    ...(r.effective_to ? { effective_to: r.effective_to } : {}),
    recorded_at: r.recorded_at,
    version: r.version,
    severity: r.severity,
    status: r.status,
    stage: ruleStage(r.version_status),
    enabled: r.enabled,
  }
}

function toDecision(d: G.DecisionOut): Decision {
  return {
    finding_id: d.finding_id,
    action: d.action,
    note: d.note,
    actor_id: d.actor_id,
    timestamp: d.timestamp,
    ...(d.escalated_to ? { escalated_to: d.escalated_to } : {}),
  }
}

const KNOWN_EVENT_TYPES: ReadonlySet<string> = new Set<EventType>([
  'QUOTE_CREATED',
  'PRICE_AGREED',
  'CREDIT_APPROVED',
  'PRODUCT_ADDED',
  'PRODUCT_REMOVED',
  'RATE_CHANGED',
  'TERM_CHANGED',
  'CONTRACT_SIGNED',
])

/**
 * Catalog events to timeline events. Quotes, approvals, products, rate, term and signature keep their own titles;
 * every other event (deal opened, disclosures, terms accepted, fees, down payment, product price) is OTHER and is
 * titled from its catalog type and payload. Product events carry the product code in new_value.
 */
export function toEvents(rows: G.DealEventOut[]): DealEvent[] {
  const typeOfProduct = new Map<string, ProductCode>()
  for (const e of rows) {
    if (e.event_type === 'PRODUCT_ADDED') {
      const id = String(e.payload.product_id ?? '')
      const code = PRODUCT_CODE_OF_TYPE[String(e.payload.product_type ?? '')]
      if (id && code) typeOfProduct.set(id, code)
    }
  }
  return rows.map((e) => {
    let type: EventType = KNOWN_EVENT_TYPES.has(e.type) ? (e.type as EventType) : 'OTHER'
    let { old_value, new_value } = e
    if (e.event_type === 'PRODUCT_ADDED') new_value = PRODUCT_CODE_OF_TYPE[String(e.payload.product_type ?? '')] ?? new_value
    if (e.event_type === 'PRODUCT_REMOVED') {
      old_value = null
      new_value = typeOfProduct.get(String(e.payload.product_id ?? '')) ?? new_value
    }
    if (e.type === 'CREDIT_APPROVED') new_value = e.payload.buy_rate === undefined ? null : String(e.payload.buy_rate)
    if (e.event_type === 'PRODUCT_PRICE_CHANGED') type = 'OTHER'
    return {
      id: e.id,
      deal_id: e.deal_id,
      seq: e.seq,
      type,
      field: e.field,
      old_value,
      new_value,
      actor_id: e.actor_id,
      reason: e.reason,
      timestamp: e.timestamp,
      version_after: e.version_after,
      hash: e.hash,
      prev_hash: e.prev_hash,
      event_type: e.event_type,
      payload: e.payload,
    }
  })
}

/** People on a deal who have no DealTrace login appear under their DMS reference. */
function staff(ref: string | null, role: string, people: User[]): User | null {
  if (!ref) return null
  return people.find((u) => u.id === ref) ?? { id: ref, name: ref, role, email: '', initials: ref.slice(0, 2).toUpperCase() }
}

/* ------------------------------------------------------------------ */
/* Session and reference data                                          */
/* ------------------------------------------------------------------ */

export function me(): Promise<User> {
  return get<User>('/me')
}

export function users(): Promise<User[]> {
  return usersCached()
}

export function providers(): Promise<Provider[]> {
  return get<Provider[]>('/providers')
}

export function dealers(): Promise<Dealer[]> {
  return dealersCached()
}

export function lenders(): Promise<Lender[]> {
  return lendersCached()
}

/** What the server is connected to (Groq, Open States) and its modes. Never includes a key. */
export function integrations(): Promise<G.IntegrationsOut> {
  return get<G.IntegrationsOut>('/integrations/status')
}

export function notifications(): Promise<AppNotification[]> {
  return get<AppNotification[]>('/notifications').then((ns) => [...ns].sort((a, b) => b.created_at.localeCompare(a.created_at)))
}

/** Marks the given notifications as read, or all of them when no ids are passed. */
export async function markRead(ids?: string[]): Promise<AppNotification[]> {
  if (ids === undefined) await post('/notifications/read-all')
  else await Promise.all(ids.map((id) => patch(`/notifications/${encodeURIComponent(id)}`, { read: true })))
  return notifications()
}

/* ------------------------------------------------------------------ */
/* Dashboard and activity                                              */
/* ------------------------------------------------------------------ */

function withNet(k: G.DashboardKpis): DashboardSummary['kpis'] {
  return { ...k, net_refund_exposure: k.net_refund_exposure ?? k.refund_exposure }
}

export async function dashboardSummary(dealerId = 'all', range: DashboardRange = '30d'): Promise<DashboardSummary> {
  const s = await get<G.DashboardSummary>('/dashboard/summary', { dealer_id: dealerId === 'all' ? undefined : dealerId, range })
  return {
    range: s.range,
    dealer_id: dealerId,
    kpis: withNet(s.kpis),
    previous: withNet(s.previous),
    scanned_series: s.scanned_series as DashboardSummary['scanned_series'],
    findings_by_day: s.findings_by_day.map((d) => ({ date: d.date, critical: d.critical ?? 0, high: d.high ?? 0, medium: d.medium ?? 0, low: d.low ?? 0 })),
    findings_by_severity: s.findings_by_severity as DashboardSummary['findings_by_severity'],
    findings_by_type: s.findings_by_type as DashboardSummary['findings_by_type'],
    exposure_by_dealer: (s.exposure_by_dealer as Omit<DashboardSummary['exposure_by_dealer'][number], 'net_refund_exposure'>[]).map((r) => ({
      ...r,
      net_refund_exposure: Number((r as { net_refund_exposure?: number }).net_refund_exposure ?? r.refund_exposure),
    })),
    top_deals: s.top_deals.map(toDeal),
    scope_dealers: s.scope_dealers ?? [],
  }
}

/** Latest meaningful audit events (decisions, new findings, assignments, rule changes), newest first. */
export function recentActivity(dealerId = 'all', limit = 8): Promise<ActivityItem[]> {
  return get<ActivityItem[]>('/activity', { limit, dealer_id: dealerId === 'all' ? undefined : dealerId })
}

/* ------------------------------------------------------------------ */
/* Findings and decisions                                              */
/* ------------------------------------------------------------------ */

export async function listFindings(
  filters: FindingFilters = {},
  sort: Sort<FindingSortField> = { field: 'severity', direction: 'desc' },
  page = 1,
  pageSize = DEFAULT_PAGE_SIZE,
): Promise<FindingList> {
  const query: Query = {
    status: filters.status,
    severity: filters.severity,
    type: filters.type,
    dealer_id: filters.dealer_id,
    deal_id: filters.deal_id,
    assignee_id: filters.assignee_id,
    min_refund: filters.min_refund,
    q: filters.q?.trim(),
    sort: sort.field,
    direction: sort.direction,
    page,
    page_size: pageSize,
  }
  const r = await get<G.FindingList>('/findings', query)
  return { items: r.items.map(toListItem), total: r.total, page: r.page, page_size: r.page_size, counts: r.counts }
}

export async function getFinding(id: string): Promise<FindingDetail> {
  const r = await get<G.FindingDetail>(`/findings/${encodeURIComponent(id)}`)
  return {
    finding: toFinding(r.finding),
    deal: toDeal(r.deal),
    dealer: toDealer(r.dealer),
    assignee: r.assignee,
    rule: r.rule ? toRule(r.rule) : null,
    decisions: r.decisions.map(toDecision).sort((a, b) => b.timestamp.localeCompare(a.timestamp)),
  }
}

/** Records a reviewer decision; the API updates the finding and appends a hash-chained audit event. */
export async function saveDecision(input: SaveDecisionInput): Promise<SaveDecisionResult> {
  const note = input.note.trim()
  if ((input.action === 'dismiss' || input.action === 'escalate') && note.length === 0) {
    throw new ApiError({ code: 'VALIDATION', message: `Add a note to ${DECISION_LABELS[input.action].toLowerCase()} ${input.finding_id}.`, status: 422 })
  }
  const body = { action: input.action, note, ...(input.action === 'escalate' && input.escalate_to ? { escalate_to: input.escalate_to } : {}) }
  const r = await post<G.SaveDecisionResult>(`/findings/${encodeURIComponent(input.finding_id)}/decision`, body)
  return { finding: toFinding(r.finding), decision: toDecision(r.decision), audit_event: r.audit_event }
}

/** A legal reviewer's note on an escalated finding: never changes its status; logged in the audit chain. */
export async function addLegalNote(findingId: string, note: string): Promise<SaveDecisionResult> {
  const text = note.trim()
  if (!text) throw new ApiError({ code: 'VALIDATION', message: 'Write the legal note first.', status: 422 })
  const r = await post<G.SaveDecisionResult>(`/findings/${encodeURIComponent(findingId)}/legal-note`, { note: text })
  return { finding: toFinding(r.finding), decision: toDecision(r.decision), audit_event: r.audit_event }
}

/** Reassigns findings (bulk assign); one hash-chained audit event per finding that changed hands. */
export async function assignFindings(ids: string[], assigneeId: string): Promise<AssignFindingsResult> {
  if (ids.length === 0) throw new ApiError({ code: 'VALIDATION', message: 'Select at least one finding.', status: 422 })
  const r = await post<G.AssignOut>('/findings/assign', { ids, assignee_id: assigneeId })
  return { updated: r.updated.map(toFinding), audit_events: r.audit_events }
}

/* ------------------------------------------------------------------ */
/* Deals                                                               */
/* ------------------------------------------------------------------ */

export async function listDeals(
  filters: DealFilters = {},
  sort: Sort<DealSortField> = { field: 'risk_score', direction: 'desc' },
  page = 1,
  pageSize = DEFAULT_PAGE_SIZE,
): Promise<DealList> {
  const r = await get<G.DealList>('/deals', {
    dealer_id: filters.dealer_id,
    status: filters.status,
    q: filters.q?.trim(),
    sort: sort.field,
    direction: sort.direction,
    page,
    page_size: pageSize,
  })
  return { ...r, items: r.items.map(toDeal) }
}

/** Audit events about a deal and about its findings, newest first. */
export function getDealActivity(dealId: string): Promise<AuditItem[]> {
  return get<AuditItem[]>(`/deals/${encodeURIComponent(dealId)}/activity`)
}

export async function getDeal(id: string): Promise<DealDetail> {
  const [raw, dealerList, lenderList, people] = await Promise.all([
    get<G.DealOut>(`/deals/${encodeURIComponent(id)}`),
    dealersCached(),
    lendersCached(),
    usersCached(),
  ])
  const deal = toDeal(raw)
  const dealer = dealerList.find((d) => d.id === deal.dealer_id)
  if (!dealer) throw new ApiError({ code: 'NOT_FOUND', message: `Rooftop ${deal.dealer_id} was not found.`, status: 404 })
  return {
    deal,
    dealer,
    lender: lenderList.find((l) => l.id === deal.lender_id) ?? null,
    fi_manager: staff(deal.fi_manager_id, 'F&I Manager', people),
    salesperson: staff(deal.salesperson_id, 'Sales Consultant', people),
  }
}

export async function getEvents(dealId: string): Promise<DealEvent[]> {
  const rows = await get<G.DealEventOut[]>(`/deals/${encodeURIComponent(dealId)}/events`)
  return toEvents([...rows].sort((a, b) => a.seq - b.seq))
}

export async function getDiff(dealId: string, fromVersion: number, toVersion: number): Promise<VersionDiff> {
  const r = await get<G.VersionDiffOut>(`/deals/${encodeURIComponent(dealId)}/diff`, { from: fromVersion, to: toVersion })
  return { ...r, deal_id: dealId } as VersionDiff
}

export function getBenefitChecks(dealId: string): Promise<BenefitCheck[]> {
  return get<BenefitCheck[]>(`/deals/${encodeURIComponent(dealId)}/benefit-checks`)
}

/** What-if on a version of a deal (the signed version when `version` is omitted). */
export function whatIf(dealId: string, params: WhatIfParams, version?: number): Promise<WhatIfResult> {
  return post<WhatIfResult>(`/deals/${encodeURIComponent(dealId)}/what-if`, {
    remove_products: params.removeProducts ?? [],
    term_months: params.termMonths ?? null,
    apr: params.apr ?? null,
    version: version ?? null,
  })
}

export function getDependencyGraph(dealId: string, fromVersion = 1, toVersion?: number): Promise<DependencyGraph> {
  return get<DependencyGraph>(`/deals/${encodeURIComponent(dealId)}/dependency-graph`, { from: fromVersion, version: toVersion })
}

/* What-if branches (saved scenarios) */

function toBranch(b: G.BranchOut): Branch {
  return { ...b, params: b.params as WhatIfParams }
}

export async function listBranches(dealId: string): Promise<Branch[]> {
  return (await get<G.BranchOut[]>(`/deals/${encodeURIComponent(dealId)}/branches`)).map(toBranch)
}

export async function createBranch(input: Pick<Branch, 'deal_id' | 'name' | 'base_version' | 'params'>): Promise<Branch> {
  const name = input.name.trim()
  if (!name) throw new ApiError({ code: 'VALIDATION', message: 'Give the branch a name.', status: 422 })
  const b = await post<G.BranchOut>(`/deals/${encodeURIComponent(input.deal_id)}/branches`, {
    name,
    base_version: input.base_version,
    params: input.params,
  })
  return toBranch(b)
}

export function deleteBranch(id: string): Promise<void> {
  return del(`/branches/${encodeURIComponent(id)}`)
}

/* ------------------------------------------------------------------ */
/* Review assistant                                                    */
/* ------------------------------------------------------------------ */

export type AssistantEvent =
  | { type: 'tool'; name: string; label: string }
  | { type: 'token'; text: string }
  | { type: 'done'; model: string | null; latency_ms: number; tools_used: string[]; source: 'live' | 'cached' }
  | { type: 'saved'; thread_id: string }

/**
 * Streams the case summary (no question) or an answer to a follow-up question about a deal. Groq runs on the
 * backend with read-only tools; each exchange is saved to the deal's assistant thread. When the model cannot answer
 * the stream ends with an `error` event, which rejects with its message (there is no substitute answer).
 */
/**
 * Streams one assistant answer. With a deal id: the deal's case summary (question null) or a follow-up. With a null
 * deal id: Ask DealTrace, the group assistant, which answers about everything the user can see.
 */
export async function streamAssistant(
  dealId: string | null,
  question: string | null,
  threadId: string | null,
  onEvent: (event: AssistantEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const path =
    dealId === null
      ? '/assistant/messages'
      : question === null
        ? `/deals/${encodeURIComponent(dealId)}/agent-summary`
        : `/deals/${encodeURIComponent(dealId)}/assistant/messages`
  const body = question === null ? {} : { message: question, thread_id: threadId }
  let failure: string | null = null
  await postStream(
    path,
    body,
    (event, data) => {
      const d = (data ?? {}) as Record<string, unknown>
      if (event === 'tool') onEvent({ type: 'tool', name: String(d.name ?? ''), label: String(d.label ?? d.name ?? '') })
      else if (event === 'token') onEvent({ type: 'token', text: String(d.text ?? '') })
      else if (event === 'done') {
        onEvent({
          type: 'done',
          model: typeof d.model === 'string' ? d.model : null,
          latency_ms: Number(d.latency_ms ?? 0),
          tools_used: Array.isArray(d.tools_used) ? d.tools_used.map(String) : [],
          source: d.source === 'cached' ? 'cached' : 'live',
        })
      } else if (event === 'saved') onEvent({ type: 'saved', thread_id: String(d.thread_id ?? '') })
      else if (event === 'error') failure = String(d.message ?? 'The assistant could not answer.')
    },
    signal,
  )
  if (failure !== null) throw new ApiError({ code: 'SERVER', message: failure })
}

/* ------------------------------------------------------------------ */
/* Rules                                                               */
/* ------------------------------------------------------------------ */

export async function listRules(filters: RuleFilters = {}, page = 1, pageSize = 100): Promise<Paginated<Rule>> {
  const r = await get<G.RulePage>('/rules', {
    status: filters.status,
    jurisdiction: filters.jurisdiction,
    q: filters.q?.trim(),
    page,
    page_size: Math.min(200, pageSize),
  })
  return { ...r, items: r.items.map(toRule) }
}

/** Pauses or resumes a rule for this dealer group. The API needs a reason and records an audit event. */
export async function toggleRule(ruleId: string, enabled: boolean, reason: string): Promise<Rule> {
  const why = reason.trim()
  if (why.length < 3) throw new ApiError({ code: 'VALIDATION', message: 'Give a reason of at least 3 characters.', status: 422 })
  return toRule(await patch<G.RuleOut>(`/rules/${encodeURIComponent(ruleId)}`, { enabled, reason: why }))
}

/** One rule with its current enabled state. */
export async function getRule(ruleId: string): Promise<Rule> {
  return toRule(await get<G.RuleOut>(`/rules/${encodeURIComponent(ruleId)}`))
}

const VERSION_STATUS: Record<string, string> = {
  draft: 'Draft',
  in_review: 'In review',
  approved: 'Approved',
  scheduled: 'Scheduled',
  active: 'Active',
  superseded: 'Superseded',
  retired: 'Retired',
  rejected: 'Rejected',
}

const ORIGIN: Record<string, string> = { gold: 'reviewed card', ai_draft: 'AI draft', human: 'edited by hand' }

/** A rule's version history, newest first. */
export async function getRuleVersions(ruleId: string): Promise<RuleVersion[]> {
  const rows = await get<G.RuleVersionOut[]>(`/rules/${encodeURIComponent(ruleId)}/versions`)
  return [...rows]
    .sort((a, b) => b.version_no - a.version_no)
    .map((v) => {
      const status = VERSION_STATUS[v.status] ?? v.status
      const parts = [`${status} (${ORIGIN[v.origin] ?? v.origin}), effective ${v.effective_from}${v.effective_to ? ` to ${v.effective_to}` : ''}.`]
      if (v.rejected_reason) parts.push(`Returned: ${v.rejected_reason}`)
      if (v.activation_error) parts.push(v.activation_error)
      return {
        rule_id: v.rule_key,
        version: `v${v.version_no}`,
        recorded_at: v.approved_at ?? `${v.effective_from}T00:00:00Z`,
        change: parts.join(' '),
        actor_id: v.approved_by ?? v.created_by ?? 'system',
      }
    })
}

/**
 * What a change to a rule would touch: affected deals, rooftops and refund exposure, from the rule's latest impact
 * replay on the stored deals (a threshold change is an estimate scaled from that replay).
 */
export async function runImpactCheck(ruleId: string, change: ImpactChange): Promise<ImpactResult> {
  const [rule, r] = await Promise.all([getRule(ruleId), post<ImpactResult>(`/rules/${encodeURIComponent(ruleId)}/impact-check`, change)])
  const summary = describeChange(change, rule)
  return { ...r, change, change_summary: r.basis === 'estimate' ? `${summary} Estimated from the latest replay.` : summary }
}

export function getBlastRadius(ruleId: string): Promise<BlastRadius> {
  return get<BlastRadius>(`/rules/${encodeURIComponent(ruleId)}/blast-radius`)
}

/* ------------------------------------------------------------------ */
/* Pricing, accuracy and synthetic data                                */
/* ------------------------------------------------------------------ */

export function pricingDispersion(filters: PricingFilters): Promise<PricingDispersion> {
  return get<PricingDispersion>('/analytics/pricing-dispersion', {
    product_code: filters.product_code,
    dealer_id: filters.dealer_id,
    segment: filters.segment,
  })
}

/** The latest detector benchmark, plus F1 for every earlier benchmark run. */
export async function getAccuracy(): Promise<Metrics> {
  const [a, runs] = await Promise.all([get<G.Accuracy>('/metrics/accuracy'), get<G.EvalRunOut[]>('/eval/runs', { kind: 'detector_benchmark' })])
  const cm = a.confusion_matrix
  return {
    dataset: a.dataset,
    overall: { precision: a.overall.precision ?? 0, recall: a.overall.recall ?? 0, f1: a.overall.f1 ?? 0 },
    per_detector: a.per_detector.map((d) => ({ detector: d.detector, precision: d.precision, recall: d.recall, f1: d.f1, support: d.support })),
    confusion_matrix: { tp: cm.tp ?? 0, fp: cm.fp ?? 0, fn: cm.fn ?? 0, tn: cm.tn ?? 0 },
    history: [...runs]
      .sort((x, y) => x.created_at.localeCompare(y.created_at))
      .map((r) => ({
        dataset: r.dataset_label,
        f1: Number((r.metrics.overall as { f1?: number } | undefined)?.f1 ?? 0),
        evaluated_at: r.created_at,
      })),
  }
}

/** Queues the detector benchmark (every active rule on every stored deal against the answer key). Admins only. */
export async function runBenchmark(): Promise<void> {
  await post('/eval/runs/detector-benchmark')
}

function toJob(j: G.SyntheticJobOut): SyntheticJob {
  const p = j.params
  const r = j.result as (Partial<SyntheticJobResult> & { deals_generated?: number }) | null
  return {
    id: j.id,
    created_at: j.created_at,
    params: {
      deal_count: Number(p.deal_count ?? 0),
      products_per_deal: Number(p.products_per_deal ?? 1.55),
      vsc_rate: Number(p.vsc_rate ?? 0.45),
      gap_rate: Number(p.gap_rate ?? 0.39),
      issue_rate: Number(p.issue_rate ?? 0.105),
      detectors: (p.detectors as FindingType[] | undefined) ?? [],
      seed: Number(p.seed ?? 0),
    },
    status: j.status,
    progress: j.progress,
    stage: j.stage,
    error: j.error ?? null,
    result:
      j.status === 'completed' && r && r.per_detector && r.actual
        ? {
            deals_generated: r.deals_generated ?? 0,
            issues_injected: r.issues_injected ?? 0,
            issues_detected: r.issues_detected ?? 0,
            true_positives: r.true_positives ?? 0,
            false_positives: r.false_positives ?? 0,
            false_negatives: r.false_negatives ?? 0,
            precision: r.precision ?? 0,
            recall: r.recall ?? 0,
            f1: r.f1 ?? 0,
            per_detector: r.per_detector,
            actual: r.actual,
          }
        : null,
  }
}

/** Generates a labelled batch on the backend (Celery), posts it through ingestion and scores the detectors on it. */
export async function startSyntheticJob(params: SyntheticJobParams): Promise<SyntheticJob> {
  return toJob(await post<G.SyntheticJobOut>('/synthetic/jobs', params))
}

export async function getSyntheticJob(id: string): Promise<SyntheticJob> {
  return toJob(await get<G.SyntheticJobOut>(`/synthetic/jobs/${encodeURIComponent(id)}`))
}

/* ------------------------------------------------------------------ */
/* Audit log                                                           */
/* ------------------------------------------------------------------ */

export function listAudit(filters: AuditFilters = {}, page = 1, pageSize = DEFAULT_PAGE_SIZE): Promise<Paginated<AuditEvent>> {
  return get<Paginated<AuditEvent>>('/audit-log', {
    actor_id: filters.actor_id,
    entity: filters.entity,
    action: filters.action,
    from: filters.from,
    to: filters.to,
    q: filters.q?.trim(),
    page,
    page_size: Math.min(200, pageSize),
  })
}

/** The actors and actions that appear in the audit log, for its filters. */
export async function getAuditFacets(): Promise<AuditFacets> {
  const f = await get<G.AuditFacets>('/audit-log/facets')
  return {
    actors: f.actors.map((a) => ({ id: a.id ?? '', name: a.name ?? a.id ?? '' })).sort((a, b) => a.name.localeCompare(b.name)),
    actions: f.actions,
  }
}

/** Recomputes every SHA-256 hash in the audit log and every deal's event chain on the server. */
export function verifyAuditChain(): Promise<ChainVerification> {
  return post<ChainVerification>('/audit-log/verify')
}

/* ------------------------------------------------------------------ */
/* Regulatory inbox                                                    */
/* ------------------------------------------------------------------ */

/** Rule versions in review, pending threshold suggestions and retirements, new watchlist items and rejected AI drafts. */
export function regulatoryInbox(): Promise<G.InboxItem[]> {
  return get<G.InboxItem[]>('/regwatch/inbox')
}

/** Follows the inbox feed (rule versions, suggestions, watchlist items as they arrive) until the signal aborts. */
export function followInbox(onEvent: (event: string) => void, signal: AbortSignal): Promise<void> {
  return getStream('/regwatch/inbox/stream', (event) => onEvent(event), signal)
}

export function getRuleVersion(id: string): Promise<G.RuleVersionOut> {
  return get<G.RuleVersionOut>(`/rule-versions/${encodeURIComponent(id)}`)
}

export type VersionDecision = 'approve' | 'request_changes' | 'reject'

/** Approve (a note is optional), request changes or reject (a comment is required) a rule version in review. */
export function decideRuleVersion(id: string, decision: VersionDecision, comment: string): Promise<G.RuleVersionOut> {
  const text = comment.trim()
  const base = `/rule-versions/${encodeURIComponent(id)}`
  if (decision === 'approve') return post<G.RuleVersionOut>(`${base}/approve`, { note: text || null })
  if (text.length < 3) return Promise.reject(new ApiError({ code: 'VALIDATION', message: 'Write a comment of at least 3 characters.', status: 422 }))
  return post<G.RuleVersionOut>(`${base}/${decision === 'reject' ? 'reject' : 'request-changes'}`, { comment: text })
}

export function thresholdSuggestions(): Promise<G.SuggestionOut[]> {
  return get<G.SuggestionOut[]>('/threshold-suggestions')
}

export function decideSuggestion(id: string, accept: boolean, comment: string): Promise<G.SuggestionOut> {
  return post<G.SuggestionOut>(`/threshold-suggestions/${encodeURIComponent(id)}/${accept ? 'accept' : 'reject'}`, { comment: comment.trim() || null })
}

export function retirements(): Promise<G.RetirementOut[]> {
  return get<G.RetirementOut[]>('/rule-retirements')
}

export function decideRetirement(id: string, accept: boolean, comment: string): Promise<G.RetirementOut> {
  const text = comment.trim()
  if (text.length < 3) return Promise.reject(new ApiError({ code: 'VALIDATION', message: 'Write a comment of at least 3 characters.', status: 422 }))
  return post<G.RetirementOut>(`/rule-retirements/${encodeURIComponent(id)}/${accept ? 'accept' : 'reject'}`, { comment: text })
}

export function watchlist(): Promise<G.WatchlistOut[]> {
  return get<G.WatchlistOut[]>('/regwatch/watchlist')
}

export function decideWatchlist(id: string, status: G.WatchlistPatch['status']): Promise<G.WatchlistOut> {
  return patch<G.WatchlistOut>(`/regwatch/watchlist/${encodeURIComponent(id)}`, { status })
}

/* ------------------------------------------------------------------ */
/* Sandbox, search and demo                                            */
/* ------------------------------------------------------------------ */

/** Runs every active rule on a deal built in the sandbox (in memory on the server; nothing is stored). */
export function sandboxEvaluate(input: SandboxInput): Promise<SandboxResult> {
  if (input.versions.length === 0) {
    return Promise.reject(new ApiError({ code: 'VALIDATION', message: 'Add at least one deal version.', status: 422 }))
  }
  const versions = [...input.versions].sort((a, b) => a.version - b.version)
  return post<SandboxResult>('/sandbox/evaluate-versions', { versions, events: input.events })
}

export function searchAll(query: string): Promise<SearchResult[]> {
  const q = query.trim()
  if (q.length === 0) return Promise.resolve([])
  return get<SearchResult[]>('/search', { q })
}

/** Starts the demo reset on the server (deals, findings and decisions go back to the seeded state). */
export async function resetDemoData(): Promise<void> {
  await post('/admin/reset')
  clearReferenceCache()
}

/* ------------------------------------------------------------------ */
/* Pre-signing guard, evidence packs, customer QR links                */
/* ------------------------------------------------------------------ */

export type DraftMenu = G.DraftMenu_Input
export type PrecheckResult = G.PrecheckOut

/** Dry run of every active rule on the draft menu (no menu: the deal's current one). Creates no findings. */
export function precheck(dealId: string, menu?: DraftMenu): Promise<PrecheckResult> {
  return post<PrecheckResult>(`/deals/${encodeURIComponent(dealId)}/precheck`, { menu: menu ?? null })
}

/** Accept the terms on this menu; with red (CARS Act) warnings open the server requires an override reason. */
export function acceptTerms(dealId: string, menu: DraftMenu, overrideReason?: string): Promise<G.AcceptOut> {
  return post<G.AcceptOut>(`/deals/${encodeURIComponent(dealId)}/precheck/accept`, {
    menu,
    override_reason: overrideReason?.trim() ? overrideReason.trim() : null,
  })
}

export function exportEvidencePack(dealId: string): Promise<G.EvidencePackOut> {
  return post<G.EvidencePackOut>(`/deals/${encodeURIComponent(dealId)}/evidence-packs`)
}

export function listDealEvidencePacks(dealId: string): Promise<G.EvidencePackOut[]> {
  return get<G.EvidencePackOut[]>(`/deals/${encodeURIComponent(dealId)}/evidence-packs`)
}

export function listEvidencePacks(): Promise<G.EvidencePackOut[]> {
  return get<G.EvidencePackOut[]>('/evidence-packs')
}

export function verifyEvidencePack(packId: string): Promise<G.VerifyOut> {
  return post<G.VerifyOut>(`/evidence-packs/${encodeURIComponent(packId)}/verify`)
}

export function downloadEvidencePack(packId: string): Promise<Blob> {
  return getBlob(`/evidence-packs/${encodeURIComponent(packId)}/download`)
}

/** The shareable deal report PDF (not stored or retained; the server logs DEAL_REPORT_EXPORTED). */
export function downloadDealReport(dealId: string): Promise<Blob> {
  return getBlob(`/deals/${encodeURIComponent(dealId)}/report`)
}

/** Tracked law documents with their legal status and the statuses a legal reviewer may move each one to. */
export function listLegalDocuments(): Promise<G.DocumentOut[]> {
  return get<G.DocumentOut[]>('/regwatch/documents')
}

/**
 * A legal reviewer records a law's new status (withdrawn, repealed, stayed, ...) with its legal date. The latest stored
 * version is the evidence. Rules citing an ended law get retirement proposals in the inbox; none is retired by itself.
 */
export function changeLegalStatus(documentId: string, toStatus: string, effectiveOn: string, note: string): Promise<G.DocumentOut> {
  const text = note.trim()
  if (text.length < 3) return Promise.reject(new ApiError({ code: 'VALIDATION', message: 'Write why the status changes (at least 3 characters).', status: 422 }))
  return post<G.DocumentOut>(`/regwatch/documents/${encodeURIComponent(documentId)}/status`, { to_status: toStatus, effective_on: effectiveOn, note: text })
}

/** The Regulatory inbox's Run RegWatch button: how many tracked law sections are left, and the last run's outcome. */
export function regwatchDemoStatus(): Promise<G.DemoRunStatus> {
  return get<G.DemoRunStatus>('/regwatch/demo-run')
}

/** Sends the next undrafted tracked law section through RegWatch; the draft appears in the inbox. */
export function runRegwatchDemo(): Promise<G.DemoRunOut> {
  return post<G.DemoRunOut>('/regwatch/demo-run')
}

export function createCustomerLink(dealId: string, baseUrl?: string): Promise<G.NewCustomerLink> {
  return post<G.NewCustomerLink>(`/deals/${encodeURIComponent(dealId)}/customer-links`, baseUrl ? { base_url: baseUrl } : {})
}

export function listCustomerLinks(dealId: string): Promise<G.CustomerLinkOut[]> {
  return get<G.CustomerLinkOut[]>(`/deals/${encodeURIComponent(dealId)}/customer-links`)
}

export function revokeCustomerLink(linkId: string): Promise<G.CustomerLinkOut> {
  return post<G.CustomerLinkOut>(`/customer-links/${encodeURIComponent(linkId)}/revoke`)
}

/** The public customer page's data. No sign-in: the token in the link is the only key. */
export function customerSummary(token: string, lang: NonNullable<G.CustomerSummary['lang']> = 'en'): Promise<G.CustomerSummary> {
  return get<G.CustomerSummary>(`/public/customer-links/${encodeURIComponent(token)}`, { lang })
}

/* ---------------- Law Time Machine ---------------- */

/** The slider's range and the dates on which the rulebook changes. */
export function rulebookTimeline(): Promise<RulebookTimeline> {
  return get<RulebookTimeline>('/time-machine/timeline')
}

/**
 * Replays stored deals against the rulebook of one date and compares with each deal's own-date verdict.
 * A simulation: the API writes no findings, no deal events and no audit entries.
 */
export function replayRulebook(input: TimeMachineInput): Promise<TimeMachineResult> {
  return post<TimeMachineResult>('/time-machine/replay', {
    as_of: input.as_of,
    include_pending: input.include_pending ?? true,
    scope: input.scope ?? {},
  })
}

/* ---------------- F&I conversation checker ---------------- */

/** Checks a pasted transcript against one deal's record. */
export function checkConversation(dealId: string, transcript: string, consent: boolean, recordedAt?: string): Promise<ConversationCheck> {
  return post<ConversationCheck>(`/deals/${encodeURIComponent(dealId)}/conversation`, {
    transcript,
    recorded_at: recordedAt ?? null,
    consent_confirmed: consent,
  })
}

/** Transcribes a recording and checks it. The audio is never stored: only its SHA-256 is kept. */
export function checkConversationAudio(dealId: string, file: File, consent: boolean, recordedAt?: string): Promise<ConversationCheck> {
  const form = new FormData()
  form.append('file', file)
  form.append('consent_confirmed', consent ? 'true' : 'false')
  if (recordedAt) form.append('recorded_at', recordedAt)
  return postForm<ConversationCheck>(`/deals/${encodeURIComponent(dealId)}/conversation/audio`, form)
}

export function listConversations(dealId: string): Promise<ConversationSummary[]> {
  return get<ConversationSummary[]>(`/deals/${encodeURIComponent(dealId)}/conversations`)
}

export function getConversation(recordingId: string): Promise<ConversationCheck> {
  return get<ConversationCheck>(`/conversations/${encodeURIComponent(recordingId)}`)
}

/* ---------------- Agent guardrail ---------------- */

/** The scripted F&I agent on one deal: it adds an oil-change plan, DealTrace blocks it, it removes it, DealTrace allows. */
export function runAgentDemo(dealId: string): Promise<G.DemoOut> {
  return post<G.DemoOut>('/agent/demo', { deal_id: dealId.trim() })
}

export const api = {
  runAgentDemo,
  me,
  users,
  providers,
  dealers,
  lenders,
  integrations,
  notifications,
  markRead,
  dashboardSummary,
  listFindings,
  getFinding,
  saveDecision,
  addLegalNote,
  assignFindings,
  recentActivity,
  listDeals,
  getDealActivity,
  getDeal,
  getEvents,
  getDiff,
  getBenefitChecks,
  whatIf,
  getDependencyGraph,
  listBranches,
  createBranch,
  deleteBranch,
  streamAssistant,
  listRules,
  toggleRule,
  getRule,
  getRuleVersions,
  runImpactCheck,
  getBlastRadius,
  pricingDispersion,
  getAccuracy,
  runBenchmark,
  startSyntheticJob,
  getSyntheticJob,
  listAudit,
  getAuditFacets,
  verifyAuditChain,
  regulatoryInbox,
  followInbox,
  getRuleVersion,
  decideRuleVersion,
  thresholdSuggestions,
  decideSuggestion,
  retirements,
  decideRetirement,
  watchlist,
  decideWatchlist,
  sandboxEvaluate,
  searchAll,
  resetDemoData,
  precheck,
  acceptTerms,
  exportEvidencePack,
  listDealEvidencePacks,
  listEvidencePacks,
  verifyEvidencePack,
  downloadEvidencePack,
  downloadDealReport,
  createCustomerLink,
  listCustomerLinks,
  regwatchDemoStatus,
  listLegalDocuments,
  changeLegalStatus,
  runRegwatchDemo,
  revokeCustomerLink,
  customerSummary,
  rulebookTimeline,
  replayRulebook,
  checkConversation,
  checkConversationAudio,
  listConversations,
  getConversation,
}
