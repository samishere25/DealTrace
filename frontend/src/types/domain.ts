/**
 * Domain types. These match the interfaces in docs/DATA.md and the shapes the DealTrace API returns
 * (src/lib/api.ts turns the generated API types in api.gen.ts into these).
 */

export type Severity = 'critical' | 'high' | 'medium' | 'low'
export type FindingStatus = 'Open' | 'In review' | 'Escalated' | 'Resolved' | 'Dismissed'
export type ProductCode = 'GAP' | 'VSC' | 'TIRE_WHEEL' | 'PAINT_FABRIC' | 'PREPAID_MAINT' | 'THEFT_ETCH'

/** email: name@harborline.example */
export interface User {
  id: string
  name: string
  role: string
  email: string
  initials: string
}

export interface Dealer {
  id: string
  name: string
  city: string
  state: 'CA'
  group: 'Harborline Auto Group'
}

export interface Product {
  code: ProductCode
  name: string
  provider_id: string
  price: number
  term_months: number
  max_miles?: number
}

/** VIN 17 chars, no I/O/Q */
export interface Vehicle {
  year: number
  make: string
  model: string
  trim: string
  vin: string
  condition: 'new' | 'used'
  msrp: number
  factory_warranty_months: number
  factory_warranty_miles: number
}

export interface DealVersion {
  version: number
  created_at: string
  actor_id: string
  reason: string | null
  vehicle_price: number
  down_payment: number
  trade_in_value: number
  trade_in_payoff: number
  amount_financed: number
  /** Annual percentage rate in percent, e.g. 7.9 */
  apr: number
  term_months: number
  monthly_payment: number
  total_of_payments: number
  products: Product[]
  label: string
}

export type DealStatus = 'In review' | 'Ready to fund' | 'Funded' | 'On hold'

export interface Deal {
  id: string
  dealer_id: string
  customer_display: string
  vehicle: Vehicle
  /** Lender reference (PCCU, SAF, GBB); null before a lender decision. */
  lender_id: string | null
  deal_date: string
  status: DealStatus
  /** DMS staff references (FM-01, SP-05) as the dealer's system records them. */
  fi_manager_id: string | null
  salesperson_id: string | null
  versions: DealVersion[]
  current_version: number
  risk_score: number
  /** Upper bound: every open finding's refund added up, even when two point at the same dollars. */
  refund_exposure: number
  /** Each dollar counted once: findings that claim the same money share one pool. */
  net_refund_exposure: number
  exposure_pools: ExposurePool[]
  customer_exposure: number
  open_findings: number
}

/** Where a deal's refund dollars come from, and whether the pool adds to the net. */
export interface ExposurePool {
  pool: string
  label: string
  amount: number
  /** Finding ids (F-2292) that claim this pool. */
  findings: string[]
  /** False when another pool already covers these dollars. */
  counted: boolean
}

export type EventType =
  | 'QUOTE_CREATED'
  | 'PRICE_AGREED'
  | 'CREDIT_APPROVED'
  | 'PRODUCT_ADDED'
  | 'PRODUCT_REMOVED'
  | 'RATE_CHANGED'
  | 'TERM_CHANGED'
  | 'PRICE_CHANGED'
  | 'CONTRACT_SIGNED'
  | 'DECISION_RECORDED'
  /** Any other recorded event (deal opened, disclosure presented, terms accepted, fee or down payment changed...). */
  | 'OTHER'

export interface DealEvent {
  id: string
  deal_id: string
  seq: number
  type: EventType
  field: string | null
  old_value: string | null
  new_value: string | null
  actor_id: string
  reason: string | null
  timestamp: string
  version_after: number
  hash: string
  prev_hash: string
  /** The catalog event type as stored (DEAL_CREATED, DISCLOSURE_PRESENTED...). Absent on sandbox drafts. */
  event_type?: string
  payload?: Record<string, unknown>
}

export type FindingType =
  | 'LATE_ADD_ON'
  | 'PAYMENT_MASKING'
  | 'RATE_AFTER_APPROVAL'
  | 'WARRANTY_OVERLAP'
  | 'LOW_BENEFIT_GAP'
  | 'DUPLICATE_COVERAGE'
  | 'MISSING_REASON'
  | 'PRICE_OUTLIER'
  | 'RECORDKEEPING_GAP'
  | 'LOWER_PAYMENT_WARNING'
  | 'FEE_AFTER_PRICE_ACCEPTED'
  | 'ADDON_NOT_REQUIRED_DISCLOSURE'
  | 'TOTAL_OF_PAYMENTS_DISCLOSURE'
  | 'THREE_DAY_CANCEL_NOTICE'
  | 'CAT_MARKING_NO_CONVERTER'
  | 'EV_OIL_CHANGE'
  | 'NITROGEN_LOW_PURITY'
  | 'PAINT_PROTECTION_VOIDS_WARRANTY'
  | 'VSC_VOID_PREEXISTING'

/** Law lane: a check against the California CARS Act. */
export const LAW_LABEL = 'Potential violation – human review required' as const
/** Policy lane: a check against Harborline's internal best-practice policy, which is not law. */
export const POLICY_LABEL = 'Policy check – review recommended' as const
export type FindingLabel = typeof LAW_LABEL | typeof POLICY_LABEL
export type FindingLane = 'law' | 'policy'

export interface EvidenceItem {
  label: string
  value: string
  event_id?: string
}

export interface Finding {
  id: string
  deal_id: string
  type: FindingType
  title: string
  severity: Severity
  status: FindingStatus
  detected_at: string
  version_from: number
  version_to: number
  rule_id?: string
  evidence: EvidenceItem[]
  /** 0 to 1 */
  uncertainty: number
  refund_exposure: number
  customer_exposure: number
  /** Null until someone is assigned. */
  assignee_id: string | null
  /** law: CARS Act check; policy: internal best-practice policy (shown with a Policy badge). */
  lane: FindingLane
  label: FindingLabel
}

export type BenefitVerdict = 'Likely benefit' | 'Partial benefit' | 'Little or no benefit'

export interface BenefitCheck {
  deal_id: string
  product_code: ProductCode
  verdict: BenefitVerdict
  score: number
  reasons: string[]
  inputs: {
    ltv: number
    negative_equity: number
    warranty_overlap_months: number
    existing_coverage: string
  }
}

export interface Rule {
  id: string
  name: string
  description: string
  jurisdiction: string
  source: string
  category: string
  effective_from: string
  effective_to?: string
  recorded_at: string
  version: string
  severity: Severity
  status: 'Active' | 'Draft'
  /** Where the shown version is: in force, approved for a later date, in review, rejected or retired. */
  stage: RuleStage
  enabled: boolean
}

export type RuleStage = 'active' | 'scheduled' | 'review' | 'rejected' | 'retired'

/** One entry in a rule's version history (rule_versions.json). */
export interface RuleVersion {
  rule_id: string
  version: string
  recorded_at: string
  /** What changed in this version, in a sentence. */
  change: string
  actor_id: string
}

export interface BlastRadius {
  rule_id: string
  change_description: string
  affected_deals: number
  affected_dealers: number
  estimated_refund_exposure: number
  sample_deal_ids: string[]
}

export type DecisionAction = 'approve' | 'fix_before_funding' | 'escalate' | 'dismiss'
/** Recorded decisions also include ones made outside the four review buttons (a fix recorded on the deal). */
export type RecordedAction = DecisionAction | 'remediated' | 'needs_info' | 'in_review' | 'legal_note'

export interface Decision {
  finding_id: string
  action: RecordedAction
  note: string
  actor_id: string
  timestamp: string
  /** Escalations: the person it was sent to. */
  escalated_to?: string
}

export interface AuditEvent {
  id: string
  timestamp: string
  actor_id: string
  action: string
  entity: string
  entity_id: string
  hash: string
  prev_hash: string
}

export interface PricingPoint {
  deal_id: string
  dealer_id: string
  product_code: ProductCode
  price: number
  segment: string
  is_outlier: boolean
}

export interface Accuracy {
  dataset: string
  overall: { precision: number; recall: number; f1: number }
  per_detector: { detector: string; precision: number; recall: number; f1: number; support: number }[]
  confusion_matrix: { tp: number; fp: number; fn: number; tn: number }
}

/* ------------------------------------------------------------------
   Supporting entities listed in docs/DATA.md without a full interface.
   ------------------------------------------------------------------ */

export interface Lender {
  id: string
  name: string
}

export interface Provider {
  id: string
  name: string
  product_codes: ProductCode[]
}

export type NotificationKind = 'finding' | 'decision' | 'rule' | 'report' | 'system'

export interface AppNotification {
  id: string
  kind: NotificationKind
  title: string
  body: string
  created_at: string
  read: boolean
  href: string
}

/** metrics.json: the Accuracy record plus F1 for earlier test sets. */
export interface Metrics extends Accuracy {
  history: { dataset: string; f1: number; evaluated_at: string }[]
}

export type DashboardRange = '7d' | '30d'

export interface DashboardSnapshot {
  open_findings: number
  high_severity_open: number
  /** Upper bound: plain sum of open findings' refunds. */
  refund_exposure: number
  /** Each dollar counted once per deal, summed over deals. */
  net_refund_exposure: number
  median_decision_minutes: number
}
