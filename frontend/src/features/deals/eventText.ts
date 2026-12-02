import {
  BadgeCheck,
  CalendarClock,
  CircleDot,
  FilePlus2,
  FileSignature,
  Gavel,
  Handshake,
  PackageMinus,
  PackagePlus,
  Percent,
  Tag,
  type LucideIcon,
} from 'lucide-react'

import { CHANGE_EVENT_TYPES, PRODUCT_CODE_OF_TYPE, PRODUCT_SHORT_NAMES, REASON_EVENT_TYPES } from '@/lib/catalog'
import { formatApr, formatMoney } from '@/lib/format'
import type { Deal, DealEvent, EventType, ProductCode } from '@/types'

export const EVENT_ICONS: Record<EventType, LucideIcon> = {
  QUOTE_CREATED: FilePlus2,
  PRICE_AGREED: Handshake,
  CREDIT_APPROVED: BadgeCheck,
  PRODUCT_ADDED: PackagePlus,
  PRODUCT_REMOVED: PackageMinus,
  RATE_CHANGED: Percent,
  TERM_CHANGED: CalendarClock,
  PRICE_CHANGED: Tag,
  CONTRACT_SIGNED: FileSignature,
  DECISION_RECORDED: Gavel,
  OTHER: CircleDot,
}

function money(raw: unknown): string {
  if (raw === null || raw === undefined || raw === '') return ''
  const n = Number(raw)
  return Number.isFinite(n) ? formatMoney(n) : String(raw)
}

/** "addon_not_required" -> "add-on not required"; "DEAL_CANCELLED" -> "Deal cancelled". */
export function humanize(code: string): string {
  const text = code.toLowerCase().replace(/_/g, ' ').replace(/\baddon\b/g, 'add-on')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Price of a product as it stands in the version an event produced (or the one before, for a removal). */
function productPrice(deal: Deal, code: ProductCode, event: DealEvent): number | undefined {
  const v = deal.versions.find((x) => x.version === event.version_after)
  const before = deal.versions.find((x) => x.version === event.version_after - 1)
  return (v?.products.find((p) => p.code === code) ?? before?.products.find((p) => p.code === code))?.price
}

/** Name of the product a catalog event points at (by product id, through the deal's PRODUCT_ADDED payloads). */
function productName(productType: unknown): string {
  const code = PRODUCT_CODE_OF_TYPE[String(productType ?? '')]
  return code ? PRODUCT_SHORT_NAMES[code] : 'Product'
}

/** Titles for recorded events the screens have no special view for, from the catalog type and payload. */
function otherTitle(event: DealEvent): string {
  const p = event.payload ?? {}
  const type = event.event_type ?? ''
  switch (type) {
    case 'DEAL_CREATED':
      return 'Deal opened'
    case 'CUSTOMER_ATTACHED':
      return 'Customer attached'
    case 'VEHICLE_SELECTED':
      return `Vehicle selected — ${[p.year, p.make, p.model, p.trim].filter(Boolean).join(' ')}`
    case 'TRADE_IN_ADDED':
      return `Trade-in added — ${money(p.acv)}`
    case 'FEE_ADDED':
      return `Fee added — ${humanize(String(p.fee_code ?? 'fee'))} ${money(p.amount)}`
    case 'FEE_CHANGED':
      return `Fee changed — ${humanize(String(p.fee_code ?? 'fee'))} ${money(p.from)} → ${money(p.to)}`
    case 'DOWN_PAYMENT_CHANGED':
      return `Down payment changed — ${money(p.from)} → ${money(p.to)}`
    case 'PRODUCT_PRICE_CHANGED':
      return `Product price changed — ${money(p.from)} → ${money(p.to)}`
    case 'FINANCE_TERMS_PROPOSED':
      return `Terms proposed — ${formatApr(Number(p.apr))} APR, ${String(p.term_months)} months`
    case 'CREDIT_APP_SUBMITTED':
      return 'Credit application submitted'
    case 'LENDER_DECISION':
      return `Lender decision — ${humanize(String(p.decision ?? ''))}`
    case 'PRODUCT_MENU_PRESENTED':
      return 'Product menu presented'
    case 'DISCLOSURE_PRESENTED':
      return `Disclosure presented — ${humanize(String(p.disclosure_type ?? ''))}`
    case 'TERMS_ACCEPTED':
      return 'Terms accepted by the customer'
    case 'DOCUMENT_GENERATED':
      return `Document generated — ${humanize(String(p.doc_type ?? ''))}`
    case 'DOCUMENT_SIGNED':
      return `Document signed — ${humanize(String(p.doc_type ?? ''))}`
    default:
      return type ? humanize(type) : 'Recorded event'
  }
}

/** A one-line title such as "GAP added — $900.00" or "Term changed — 60 → 72 months". */
export function eventTitle(event: DealEvent, deal: Deal): string {
  switch (event.type) {
    case 'QUOTE_CREATED':
      return `Quote created — ${money(event.new_value)}`
    case 'PRICE_AGREED':
      return `Price agreed — ${money(event.new_value)}`
    case 'CREDIT_APPROVED':
      return event.new_value === null ? 'Credit approved' : `Credit approved — ${formatApr(Number(event.new_value))} APR`
    case 'PRODUCT_ADDED':
    case 'PRODUCT_REMOVED': {
      const code = event.new_value as ProductCode
      const name = PRODUCT_SHORT_NAMES[code] ?? (event.payload ? productName(event.payload.product_type) : (event.new_value ?? 'Product'))
      const price = productPrice(deal, code, event)
      return `${name} ${event.type === 'PRODUCT_ADDED' ? 'added' : 'removed'}${price === undefined ? '' : ` — ${formatMoney(price)}`}`
    }
    case 'RATE_CHANGED':
      return `APR changed — ${formatApr(Number(event.old_value))} → ${formatApr(Number(event.new_value))}`
    case 'TERM_CHANGED':
      return `Term changed — ${event.old_value} → ${event.new_value} months`
    case 'PRICE_CHANGED':
      return `Price changed — ${money(event.old_value)} → ${money(event.new_value)}`
    case 'CONTRACT_SIGNED': {
      const v = deal.versions.find((x) => x.version === event.version_after)
      return v ? `Contract signed — ${formatMoney(v.monthly_payment)} a month for ${v.term_months} months` : 'Contract signed'
    }
    case 'DECISION_RECORDED':
      return `Decision recorded${event.new_value ? ` — ${event.new_value}` : ''}`
    case 'OTHER':
      return otherTitle(event)
  }
}

/**
 * Whether an event should carry a reason. Recorded events need one when their catalog type has a reason code
 * (rate, term, down payment, fee or product price changes, product removals); sandbox drafts use the change types.
 */
export function needsReason(event: Pick<DealEvent, 'type' | 'event_type'>): boolean {
  return event.event_type ? REASON_EVENT_TYPES.has(event.event_type) : CHANGE_EVENT_TYPES.includes(event.type)
}
