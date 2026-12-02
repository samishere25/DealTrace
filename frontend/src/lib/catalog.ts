import { LAW_LABEL, POLICY_LABEL, type DetectorType, type EventType, type FindingLabel, type FindingLane, type FindingType, type ProductCode, type Severity } from '@/types'

export const PRODUCT_NAMES: Record<ProductCode, string> = {
  GAP: 'GAP waiver',
  VSC: 'Service contract',
  TIRE_WHEEL: 'Tire and wheel protection',
  PAINT_FABRIC: 'Paint and fabric protection',
  PREPAID_MAINT: 'Prepaid maintenance',
  THEFT_ETCH: 'Theft deterrent etch',
}

/** Product name for use mid-sentence: "service contract", but "GAP waiver" keeps its acronym. */
export function productNameInSentence(code: ProductCode): string {
  return lowerFirst(PRODUCT_NAMES[code])
}

/** Lowercases the first letter unless the first word is an acronym (GAP, F&I). */
export function lowerFirst(text: string): string {
  const firstWord = text.split(' ')[0] ?? ''
  if (firstWord.length > 1 && firstWord === firstWord.toUpperCase()) return text
  return text.charAt(0).toLowerCase() + text.slice(1)
}

/** Short names for event titles: "GAP added — $900.00". */
export const PRODUCT_SHORT_NAMES: Record<ProductCode, string> = {
  GAP: 'GAP',
  VSC: 'Service contract',
  TIRE_WHEEL: 'Tire and wheel',
  PAINT_FABRIC: 'Paint and fabric',
  PREPAID_MAINT: 'Prepaid maintenance',
  THEFT_ETCH: 'Theft etch',
}

/** Typical selling price range per product, used for seed and synthetic data. */
export const PRODUCT_PRICE_RANGES: Record<ProductCode, readonly [number, number]> = {
  GAP: [595, 1295],
  VSC: [1495, 3495],
  TIRE_WHEEL: [499, 1099],
  PAINT_FABRIC: [399, 899],
  PREPAID_MAINT: [549, 1249],
  THEFT_ETCH: [199, 499],
}

export const PRODUCT_PROVIDER: Record<ProductCode, string> = {
  GAP: 'PRV-01',
  THEFT_ETCH: 'PRV-01',
  VSC: 'PRV-02',
  PREPAID_MAINT: 'PRV-02',
  TIRE_WHEEL: 'PRV-03',
  PAINT_FABRIC: 'PRV-03',
}

export const FINDING_TYPE_LABELS: Record<FindingType, string> = {
  LATE_ADD_ON: 'Late add-on',
  PAYMENT_MASKING: 'Payment masking',
  RATE_AFTER_APPROVAL: 'Rate after approval',
  WARRANTY_OVERLAP: 'Warranty overlap',
  LOW_BENEFIT_GAP: 'Low-benefit GAP',
  DUPLICATE_COVERAGE: 'Duplicate coverage',
  MISSING_REASON: 'Missing change reason',
  PRICE_OUTLIER: 'Price outlier',
  RECORDKEEPING_GAP: 'Recordkeeping gap',
  LOWER_PAYMENT_WARNING: 'Lower payment without warning',
  FEE_AFTER_PRICE_ACCEPTED: 'Fee after price accepted',
  ADDON_NOT_REQUIRED_DISCLOSURE: 'Add-on disclosure missing',
  TOTAL_OF_PAYMENTS_DISCLOSURE: 'Total of payments not shown',
  THREE_DAY_CANCEL_NOTICE: '3-day cancellation notice missing',
  CAT_MARKING_NO_CONVERTER: 'Catalytic marking without converter',
  EV_OIL_CHANGE: 'Oil-change plan on an EV',
  NITROGEN_LOW_PURITY: 'Nitrogen fill below 95% purity',
  PAINT_PROTECTION_VOIDS_WARRANTY: 'Protection voids paint warranty',
  VSC_VOID_PREEXISTING: 'Service contract void (preexisting)',
}

/**
 * Which lane each finding type belongs to. Only the CARS Act check is law; everything else is checked against
 * the internal best-practice policy (docs/policies/DEALTRACE_POLICY_v1.md in the backend), which is not law.
 */
export const FINDING_LANE: Record<FindingType, FindingLane> = {
  LATE_ADD_ON: 'policy',
  PAYMENT_MASKING: 'policy',
  RATE_AFTER_APPROVAL: 'policy',
  WARRANTY_OVERLAP: 'policy',
  LOW_BENEFIT_GAP: 'policy',
  DUPLICATE_COVERAGE: 'policy',
  MISSING_REASON: 'policy',
  PRICE_OUTLIER: 'policy',
  RECORDKEEPING_GAP: 'policy',
  FEE_AFTER_PRICE_ACCEPTED: 'policy',
  LOWER_PAYMENT_WARNING: 'law',
  ADDON_NOT_REQUIRED_DISCLOSURE: 'law',
  TOTAL_OF_PAYMENTS_DISCLOSURE: 'law',
  THREE_DAY_CANCEL_NOTICE: 'law',
  CAT_MARKING_NO_CONVERTER: 'law',
  EV_OIL_CHANGE: 'law',
  NITROGEN_LOW_PURITY: 'law',
  PAINT_PROTECTION_VOIDS_WARRANTY: 'law',
  VSC_VOID_PREEXISTING: 'law',
}

export const LANE_LABEL: Record<FindingLane, FindingLabel> = { law: LAW_LABEL, policy: POLICY_LABEL }

export const DETECTOR_LABELS: Record<DetectorType, string> = {
  LATE_ADD_ON: 'Late add-on',
  PAYMENT_MASKING: 'Payment masking',
  RATE_AFTER_APPROVAL: 'Rate after approval',
  MISSING_REASON: 'Missing reason',
}

export const EVENT_TYPE_LABELS: Record<EventType, string> = {
  QUOTE_CREATED: 'Quote created',
  PRICE_AGREED: 'Price agreed',
  CREDIT_APPROVED: 'Credit approved',
  PRODUCT_ADDED: 'Product added',
  PRODUCT_REMOVED: 'Product removed',
  RATE_CHANGED: 'Rate changed',
  TERM_CHANGED: 'Term changed',
  PRICE_CHANGED: 'Price changed',
  CONTRACT_SIGNED: 'Contract signed',
  DECISION_RECORDED: 'Decision recorded',
  OTHER: 'Recorded event',
}

/** Catalog events whose payload carries a reason code, so a missing one is shown on the timeline. */
export const REASON_EVENT_TYPES: ReadonlySet<string> = new Set([
  'RATE_CHANGED',
  'TERM_CHANGED',
  'DOWN_PAYMENT_CHANGED',
  'FEE_CHANGED',
  'PRODUCT_PRICE_CHANGED',
  'PRODUCT_REMOVED',
])

/** Backend product types (event payloads) to the product codes the screens use. */
export const PRODUCT_CODE_OF_TYPE: Record<string, ProductCode> = {
  GAP: 'GAP',
  VSC: 'VSC',
  TIRE_WHEEL: 'TIRE_WHEEL',
  APPEARANCE: 'PAINT_FABRIC',
  MAINTENANCE: 'PREPAID_MAINT',
  THEFT: 'THEFT_ETCH',
}

/** Events that change deal terms and therefore need a recorded reason. */
export const CHANGE_EVENT_TYPES: readonly EventType[] = [
  'PRODUCT_ADDED',
  'PRODUCT_REMOVED',
  'RATE_CHANGED',
  'TERM_CHANGED',
  'PRICE_CHANGED',
]

export const SEVERITY_RANK: Record<Severity, number> = { critical: 4, high: 3, medium: 2, low: 1 }

/** Finding order inside one deal (also the order ids are assigned in). */
export const FINDING_TYPE_ORDER: readonly FindingType[] = [
  'LATE_ADD_ON',
  'PAYMENT_MASKING',
  'RATE_AFTER_APPROVAL',
  'WARRANTY_OVERLAP',
  'LOW_BENEFIT_GAP',
  'DUPLICATE_COVERAGE',
  'PRICE_OUTLIER',
  'MISSING_REASON',
  'LOWER_PAYMENT_WARNING',
  'RECORDKEEPING_GAP',
]

/** Actor id used for automated actions (scans, detector runs). */
export const SYSTEM_ACTOR_ID = 'system'
