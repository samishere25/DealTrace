import type { DraftMenu, PrecheckResult } from '@/lib/api'

/** Catalog product types (the server's names, app/events/schemas.py PRODUCT_NAMES). */
export const MENU_PRODUCTS = [
  { type: 'GAP', name: 'GAP' },
  { type: 'VSC', name: 'Service contract' },
  { type: 'TIRE_WHEEL', name: 'Tire and wheel' },
  { type: 'APPEARANCE', name: 'Paint and fabric' },
  { type: 'MAINTENANCE', name: 'Prepaid maintenance' },
  { type: 'THEFT', name: 'Theft deterrent' },
] as const

export type MenuProductType = (typeof MENU_PRODUCTS)[number]['type']
export type DisclosureType = NonNullable<DraftMenu['disclosures']>[number]

export const DISCLOSURES: { type: DisclosureType; label: string }[] = [
  { type: 'total_price', label: 'Total price' },
  { type: 'addon_not_required', label: 'Add-ons are not required' },
  { type: 'total_of_payments', label: 'Total of payments' },
  { type: 'lower_payment_warning', label: 'Lower payments can cost more in total' },
]

export const TERM_OPTIONS = [24, 36, 48, 60, 72, 84] as const

/** The menu as the panel edits it: every value a string, so inputs keep what the user typed. */
export interface MenuForm {
  apr: string
  term_months: number
  down_payment: string
  products: { product_type: MenuProductType; price: string; term_months: number | null }[]
  compares_lower_payment: boolean
  disclosures: DisclosureType[]
  reason_code: string
}

export function toForm(menu: PrecheckResult['menu']): MenuForm {
  return {
    apr: String(Number(menu.apr)),
    term_months: menu.term_months,
    down_payment: String(Number(menu.down_payment)),
    products: (menu.products ?? []).map((p) => ({ product_type: p.product_type, price: String(Number(p.price)), term_months: p.term_months ?? null })),
    compares_lower_payment: menu.compares_lower_payment ?? false,
    disclosures: [...(menu.disclosures ?? [])],
    reason_code: menu.reason_code ?? '',
  }
}

const MONEY = /^\d{1,7}(\.\d{1,2})?$/
const RATE = /^\d{1,2}(\.\d{1,3})?$/

/** The first problem with the form, or null when it can be checked. */
export function formError(form: MenuForm): string | null {
  if (!RATE.test(form.apr.trim()) || Number(form.apr) > 36) return 'APR must be a number from 0 to 36, with up to 3 decimals.'
  if (!MONEY.test(form.down_payment.trim())) return 'Down payment must be an amount in dollars, like 6000 or 6000.00.'
  for (const p of form.products) {
    if (!MONEY.test(p.price.trim()) || Number(p.price) > 100000) {
      return `${productName(p.product_type)} price must be an amount in dollars.`
    }
  }
  if (form.reason_code.length > 40) return 'The reason code can be at most 40 characters.'
  return null
}

/** The request body. Money and rates go as strings with fixed decimals (the server keeps them as decimals). */
export function toMenu(form: MenuForm): DraftMenu {
  return {
    apr: Number(form.apr).toFixed(3),
    term_months: form.term_months,
    down_payment: Number(form.down_payment).toFixed(2),
    products: form.products.map((p) => ({ product_type: p.product_type, price: Number(p.price).toFixed(2), term_months: p.term_months })),
    compares_lower_payment: form.compares_lower_payment,
    disclosures: form.disclosures,
    reason_code: form.reason_code.trim() ? form.reason_code.trim() : null,
  }
}

export function productName(type: string): string {
  return MENU_PRODUCTS.find((p) => p.type === type)?.name ?? type
}

export function toggleProduct(form: MenuForm, type: MenuProductType, price: string): MenuForm {
  const has = form.products.some((p) => p.product_type === type)
  return {
    ...form,
    products: has ? form.products.filter((p) => p.product_type !== type) : [...form.products, { product_type: type, price, term_months: null }],
  }
}

export function toggleDisclosure(form: MenuForm, type: DisclosureType): MenuForm {
  const has = form.disclosures.includes(type)
  return { ...form, disclosures: has ? form.disclosures.filter((d) => d !== type) : [...form.disclosures, type] }
}

export type GuardLevel = PrecheckResult['status']

export const LEVEL_TEXT: Record<GuardLevel, { title: string; body: string }> = {
  red: {
    title: 'CARS Act warning',
    body: 'Fix this before the customer accepts the terms. Accepting anyway needs an override reason, which is logged.',
  },
  amber: { title: 'Policy check', body: 'Harborline policy flags this menu. Review it before the customer accepts.' },
  green: { title: 'Clear', body: 'No active rule fires on this menu.' },
}
