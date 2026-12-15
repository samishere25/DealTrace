import type {
  AuditEvent,
  Deal,
  DealEvent,
  DealStatus,
  DealVersion,
  DashboardRange,
  DashboardSnapshot,
  Dealer,
  Decision,
  DecisionAction,
  EvidenceItem,
  Finding,
  FindingStatus,
  FindingType,
  Lender,
  PricingPoint,
  ProductCode,
  Rule,
  Severity,
  User,
} from './domain'

export interface Paginated<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export type SortDirection = 'asc' | 'desc'

export interface Sort<F extends string> {
  field: F
  direction: SortDirection
}

/* ---------------- Finance and what-if ---------------- */

export interface LoanFigures {
  amount_financed: number
  apr: number
  term_months: number
  monthly_payment: number
  total_of_payments: number
  total_interest: number
}

export interface WhatIfParams {
  removeProducts?: ProductCode[]
  termMonths?: number
  apr?: number
}

export interface WhatIfResult {
  base: LoanFigures
  scenario: LoanFigures
  removed_products: { code: ProductCode; name: string; price: number }[]
  difference: {
    amount_financed: number
    monthly_payment: number
    total_of_payments: number
    total_interest: number
  }
}

export interface Branch {
  id: string
  deal_id: string
  name: string
  base_version: number
  params: WhatIfParams
  created_at: string
  created_by: string
}

/* ---------------- Detectors ---------------- */

export type DetectorType = 'LATE_ADD_ON' | 'PAYMENT_MASKING' | 'RATE_AFTER_APPROVAL' | 'MISSING_REASON'

/** A finding produced by a detector, before it is stored with an id, status and assignee. */
export interface DetectedFinding {
  type: FindingType
  title: string
  severity: Severity
  version_from: number
  version_to: number
  rule_id?: string
  evidence: EvidenceItem[]
  uncertainty: number
  refund_exposure: number
  customer_exposure: number
  /** Products this finding is about; used to avoid counting a refund twice. */
  product_codes: ProductCode[]
}

/* ---------------- Hash chain ---------------- */

export interface ChainVerification {
  valid: boolean
  total: number
  checked: number
  first_invalid_index: number | null
  first_invalid_id: string | null
  reason: string | null
  /** Hash of the last record in the chain; null when the chain is broken or empty. */
  head_hash: string | null
  verified_at?: string
  /** Deal event chains checked alongside the audit log, and the deals whose chain is broken. */
  deals_checked?: number
  deals_broken?: string[]
}

/* ---------------- Findings and queue ---------------- */

export interface FindingFilters {
  /** 'open' means Open or In review. */
  status?: FindingStatus[] | 'open' | 'closed'
  severity?: Severity[]
  type?: FindingType[]
  dealer_id?: string
  deal_id?: string
  assignee_id?: string
  /** Only findings with at least this refund exposure. */
  min_refund?: number
  q?: string
}

export type FindingSortField = 'severity' | 'detected_at' | 'refund_exposure' | 'customer_exposure' | 'uncertainty'

export interface FindingListItem extends Finding {
  dealer_id: string
  dealer_name: string
  customer_display: string
  vehicle_label: string
  deal_status: DealStatus
}

export interface FindingCounts {
  all: number
  open: number
  /** In review, including escalated findings. */
  in_review: number
  escalated: number
  resolved: number
  dismissed: number
}

export interface FindingList extends Paginated<FindingListItem> {
  counts: FindingCounts
}

export interface FindingDetail {
  finding: Finding
  deal: Deal
  dealer: Dealer
  assignee: User | null
  rule: Rule | null
  decisions: Decision[]
}

export interface SaveDecisionInput {
  finding_id: string
  action: DecisionAction
  note: string
  /** Escalations: the compliance officer or legal reviewer the finding goes to. */
  escalate_to?: string
}

export interface SaveDecisionResult {
  finding: Finding
  decision: Decision
  audit_event: AuditEvent
}

/* ---------------- Deals ---------------- */

export interface DealFilters {
  dealer_id?: string
  status?: DealStatus[]
  q?: string
}

export type DealSortField = 'risk_score' | 'deal_date' | 'refund_exposure' | 'customer_exposure' | 'open_findings'

export interface DealList extends Paginated<Deal> {
  /** All deals scanned in the last 30 days, including the ones cleared automatically and not stored. */
  total_scanned: number
  /** Stored (flagged) deals for the same rooftop, ignoring the status and search filters. */
  flagged_total: number
}

/** An audit event with the actor's name, for lists. */
export type AuditItem = AuditEvent & { actor_name: string }

export interface DealDetail {
  deal: Deal
  dealer: Dealer
  lender: Lender | null
  /** The DMS staff on the deal. Staff without a DealTrace login show their DMS reference. */
  fi_manager: User | null
  salesperson: User | null
}

/* ---------------- Version diff and dependency graph ---------------- */

export type DiffFieldKey =
  | 'vehicle_price'
  | 'down_payment'
  | 'trade_in_value'
  | 'trade_in_payoff'
  | 'amount_financed'
  | 'apr'
  | 'term_months'
  | 'monthly_payment'
  | 'total_of_payments'

export interface FieldChange {
  field: DiffFieldKey
  label: string
  kind: 'money' | 'percent' | 'months'
  before: number
  after: number
  delta: number
}

export interface ProductChange {
  code: ProductCode
  name: string
  before: { price: number; term_months: number; max_miles?: number }
  after: { price: number; term_months: number; max_miles?: number }
  price_delta: number
}

export interface VersionDiff {
  deal_id?: string
  from_version: number
  to_version: number
  from_created_at: string
  to_created_at: string
  changes: FieldChange[]
  products_added: { code: ProductCode; name: string; price: number; term_months: number; max_miles?: number }[]
  products_removed: { code: ProductCode; name: string; price: number; term_months: number; max_miles?: number }[]
  products_changed: ProductChange[]
  has_changes: boolean
}

export type GraphNodeId =
  | 'vehicle_price'
  | 'down_payment'
  | 'products'
  | 'amount_financed'
  | 'apr'
  | 'term_months'
  | 'monthly_payment'
  | 'total_of_payments'

export interface GraphNode {
  id: GraphNodeId
  label: string
  kind: 'input' | 'derived'
  unit: 'money' | 'percent' | 'months'
}

export interface GraphEdge {
  from: GraphNodeId
  to: GraphNodeId
}

export type GraphValues = Record<GraphNodeId, number>

export interface GraphExplanation {
  changed_inputs: GraphNodeId[]
  affected: GraphNodeId[]
  before: GraphValues
  after: GraphValues
  sentences: string[]
  summary: string
  /** One sentence on why the monthly payment moved, for example "Payment fell $85.89 because the term rose from 60 to 72 months, even though $3,300.00 of products was added." */
  headline: string
}

export interface DependencyGraph {
  deal_id: string
  from_version: number
  to_version: number
  nodes: GraphNode[]
  edges: GraphEdge[]
  order: GraphNodeId[]
  explanation: GraphExplanation
}

/* ---------------- Dashboard ---------------- */

export interface DashboardKpis extends DashboardSnapshot {
  deals_scanned: number
}

export interface DashboardSummary {
  range: DashboardRange
  dealer_id: string
  kpis: DashboardKpis
  previous: DashboardKpis
  scanned_series: { date: string; scanned: number }[]
  /** Findings detected per Pacific calendar day (all statuses), one entry per day of the range. */
  findings_by_day: { date: string; critical: number; high: number; medium: number; low: number }[]
  findings_by_severity: { severity: Severity; count: number }[]
  findings_by_type: { type: FindingType; label: string; count: number }[]
  /** Per rooftop: the plain sum (upper bound) and the net, each deal's dollars counted once. */
  exposure_by_dealer: { dealer_id: string; dealer_name: string; refund_exposure: number; net_refund_exposure: number; open_findings: number }[]
  top_deals: Deal[]
  /** Rooftops the signed-in user can see when that is not the whole group; empty means every rooftop. */
  scope_dealers: string[]
}

/* ---------------- Activity feed ---------------- */

export interface ActivityItem {
  id: string
  timestamp: string
  actor_id: string
  actor_name: string
  kind: 'finding' | 'decision' | 'deal' | 'rule' | 'report'
  /** Sentence without the actor, for example "marked F-2291 Fix before funding". */
  text: string
  /** Page the item links to, or null. */
  href: string | null
}

export interface AssignFindingsResult {
  updated: Finding[]
  audit_events: AuditEvent[]
}

/* ---------------- Impact check (blast radius) ---------------- */

export type ImpactChangeType = 'effective_date' | 'threshold' | 'disable'

export interface ImpactChange {
  type: ImpactChangeType
  /** New effective date, YYYY-MM-DD, for effective_date. */
  effective_date?: string
  /** How much stricter (positive) or looser (negative) the threshold becomes, in percent, for threshold. */
  threshold_pct?: number
}

export interface ImpactRooftop {
  dealer_id: string
  dealer_name: string
  deals: number
  refund_exposure: number
}

export interface ImpactSampleDeal {
  deal_id: string
  customer_display: string
  dealer_id: string
  dealer_name: string
  vehicle_label: string
  status: DealStatus
  risk_score: number
  refund_exposure: number
  /** Findings on this deal that cite the rule. */
  findings_citing_rule: number
}

export interface ImpactResult {
  rule_id: string
  change: ImpactChange
  /** The change in a sentence, for the result header. */
  change_summary: string
  /** What the latest version of the rule changed, from the blast radius data. */
  latest_change: string
  affected_deals: number
  affected_dealers: number
  estimated_refund_exposure: number
  by_rooftop: ImpactRooftop[]
  sample_deals: ImpactSampleDeal[]
  /** Deals in the rule's latest impact replay that the result is drawn from. */
  scanned_deals: number
  /** replay: counted on the replayed deals; estimate: a threshold change scaled from the replay. */
  basis: 'replay' | 'estimate'
  run_finished_at: string | null
}

/* ---------------- Rules ---------------- */

export interface RuleFilters {
  status?: Rule['status']
  jurisdiction?: string
  q?: string
}

/* ---------------- Pricing ---------------- */

export interface PricingFilters {
  product_code: ProductCode
  dealer_id?: string
  segment?: string
}

export interface PriceStats {
  count: number
  min: number
  p25: number
  median: number
  p75: number
  max: number
  outliers: number
}

export interface PricingDispersion {
  /** Deals among the points that are stored in DealTrace, so they have a page to link to. */
  stored_deal_ids: string[]
  product_code: ProductCode
  points: PricingPoint[]
  overall: PriceStats
  by_dealer: (PriceStats & { dealer_id: string; dealer_name: string })[]
  segments: string[]
}

/* ---------------- Synthetic data ---------------- */

export interface SyntheticJobParams {
  deal_count: number
  /** Average add-on products per deal. */
  products_per_deal: number
  /** Share of deals with a service contract, 0 to 1. */
  vsc_rate: number
  /** Share of deals with GAP, 0 to 1. */
  gap_rate: number
  /** Share of deals that get an injected issue, 0 to 1. */
  issue_rate: number
  /** Finding types to score; empty scores every active rule. */
  detectors: FindingType[]
  seed: number
}

export interface SyntheticJobResult {
  deals_generated: number
  issues_injected: number
  /** Flags the detectors raised in total (true plus false). */
  issues_detected: number
  true_positives: number
  false_positives: number
  false_negatives: number
  precision: number
  recall: number
  f1: number
  per_detector: {
    detector: FindingType
    rule_key: string
    injected: number
    detected: number
    true_positives: number
    false_positives: number
    false_negatives: number
  }[]
  /** What the generated deals actually look like, to compare with the settings. */
  actual: { products_per_deal: number; vsc_rate: number; gap_rate: number; issue_rate: number }
}

export interface SyntheticJob {
  id: string
  created_at: string
  params: SyntheticJobParams
  status: 'running' | 'completed' | 'failed'
  progress: number
  stage: string
  result: SyntheticJobResult | null
  /** Why the job failed, from the worker. */
  error: string | null
}

/* ---------------- Audit ---------------- */

export interface AuditFilters {
  actor_id?: string
  entity?: string
  /** Matches the start of the action, so "Decision recorded" finds every decision. */
  action?: string
  /** Pacific calendar days, YYYY-MM-DD, inclusive. */
  from?: string
  to?: string
  q?: string
}

/** The values the audit filters offer. */
export interface AuditFacets {
  actors: { id: string; name: string }[]
  /** Actions with any ": detail" removed, for example "Decision recorded". */
  actions: string[]
}

/* ---------------- Sandbox ---------------- */

export interface SandboxInput {
  versions: DealVersion[]
  events: DealEvent[]
}

export interface SandboxResult {
  findings: DetectedFinding[]
  current: LoanFigures
  diff: VersionDiff | null
}

/* ---------------- Search ---------------- */

export interface SearchResult {
  kind: 'deal' | 'finding' | 'rule' | 'dealer'
  id: string
  title: string
  subtitle: string
  href: string
}


/* ---------------- Law Time Machine ---------------- */

/** One date on which the rulebook changes: a stop on the slider. */
export interface RulebookStop {
  on: string
  label: string
  rule_keys: string[]
  kind: 'in_force' | 'retired' | 'scheduled'
}

export interface RulebookTimeline {
  earliest_deal: string | null
  latest_deal: string | null
  today: string
  stops: RulebookStop[]
  min_date: string
  max_date: string
}

export interface RuleInForce {
  rule_key: string
  title: string
  lane: 'law' | 'policy'
  version_no: number
  status: string
  effective_from: string
  effective_to: string | null
  enabled: boolean
}

export interface RuleDelta {
  rule_key: string
  title: string
  lane: 'law' | 'policy'
  severity: Severity
  as_of_fires: number
  baseline_fires: number
  delta: number
  as_of_exposure: number
  version_no: number
  in_force: boolean
}

/** How one deal's verdict moved between its own rulebook and the chosen date's. */
export type Movement = 'newly_failing' | 'no_longer_failing' | 'unchanged_failing' | 'unchanged_clear'

export interface TimeMachineDeal {
  deal_id: string
  deal_number: string
  dealer_name: string
  customer_display: string | null
  contracted_on: string | null
  movement: Movement
  rule_keys: string[]
  exposure: number
}

export interface TimeMachineScope {
  dealer_id?: string | null
  contracted_from?: string | null
  contracted_to?: string | null
  limit?: number
}

export interface TimeMachineInput {
  as_of: string
  include_pending?: boolean
  scope?: TimeMachineScope
}

export interface TimeMachineResult {
  as_of: string
  baseline: 'deal_date'
  rulebook: RuleInForce[]
  scanned_deals: number
  total_deals: number
  as_of_failing_deals: number
  baseline_failing_deals: number
  newly_failing_deals: number
  no_longer_failing_deals: number
  as_of_exposure: number
  baseline_exposure: number
  exposure_delta: number
  by_rule: RuleDelta[]
  deals: TimeMachineDeal[]
  truncated: boolean
  elapsed_ms: number
}

/* ---------------- F&I conversation checker ---------------- */

export type ClaimVerdict = 'contradicted' | 'supported' | 'unverifiable'
export type ClaimSpeaker = 'fi_manager' | 'customer' | 'unknown'

export interface SpokenClaim {
  id: string
  claim_type: string
  speaker: ClaimSpeaker
  quote: string
  quote_start: number | null
  /** Seconds into the recording when it was said (Whisper segments or [mm:ss] stamps), when known. */
  quote_time_s: number | null
  subject: string | null
  spoken_value: string | null
  record_value: string | null
  verdict: ClaimVerdict
  severity: Severity
  lane: 'law' | 'policy'
  label: string
  rule_key: string | null
  citation: string | null
  explanation: string
  evidence: Record<string, unknown>
}

export interface ConversationRecording {
  id: string
  deal_number: string
  source: 'audio' | 'transcript'
  status: string
  transcript: string
  transcript_sha256: string
  audio_sha256: string | null
  audio_filename: string | null
  duration_s: number | null
  language: string | null
  speaker_attribution: 'provided' | 'model'
  transcribe_model: string | null
  claims_model: string | null
  recorded_at: string | null
  created_at: string
  created_by_name: string | null
  /** The person who ran the check confirmed that every party agreed to be recorded. */
  consent_confirmed: boolean
  /** Statements carry times. */
  timed: boolean
}

export interface ConversationCheck {
  recording: ConversationRecording
  claims: SpokenClaim[]
  contradicted: number
  unverifiable: number
  supported: number
  law_lane: number
  policy_lane: number
}

export interface ConversationSummary {
  id: string
  source: 'audio' | 'transcript'
  status: string
  created_at: string
  recorded_at: string | null
  duration_s: number | null
  claims: number
  contradicted: number
  worst_severity: Severity | null
}
