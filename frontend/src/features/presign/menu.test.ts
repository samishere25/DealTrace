import { describe, expect, it } from 'vitest'

import { formError, toForm, toMenu, toggleDisclosure, toggleProduct, type MenuForm } from '@/features/presign/menu'

const SERVER_MENU = {
  apr: '7.900',
  term_months: 72,
  down_payment: '6000.00',
  products: [
    { product_type: 'GAP' as const, price: '900.00', term_months: 72 },
    { product_type: 'VSC' as const, price: '2400.00', term_months: 72 },
  ],
  compares_lower_payment: true,
  disclosures: ['total_price' as const, 'total_of_payments' as const],
  reason_code: null,
}

describe('pre-sign menu form', () => {
  it('round-trips the server menu with fixed decimals', () => {
    const form = toForm(SERVER_MENU)
    expect(form.apr).toBe('7.9')
    expect(form.down_payment).toBe('6000')
    const menu = toMenu(form)
    expect(menu.apr).toBe('7.900')
    expect(menu.down_payment).toBe('6000.00')
    expect(menu.products).toEqual([
      { product_type: 'GAP', price: '900.00', term_months: 72 },
      { product_type: 'VSC', price: '2400.00', term_months: 72 },
    ])
    expect(menu.reason_code).toBeNull()
  })

  it('rejects values the server would refuse', () => {
    const form = toForm(SERVER_MENU)
    expect(formError(form)).toBeNull()
    expect(formError({ ...form, apr: '40' })).toMatch(/APR/)
    expect(formError({ ...form, apr: 'abc' })).toMatch(/APR/)
    expect(formError({ ...form, down_payment: '-5' })).toMatch(/Down payment/)
    const badPrice: MenuForm = { ...form, products: [{ product_type: 'GAP', price: '9.999', term_months: null }] }
    expect(formError(badPrice)).toMatch(/GAP price/)
  })

  it('toggles products and disclosures', () => {
    const form = toForm(SERVER_MENU)
    const noVsc = toggleProduct(form, 'VSC', '2400')
    expect(noVsc.products.map((p) => p.product_type)).toEqual(['GAP'])
    expect(toggleProduct(noVsc, 'VSC', '2400').products.map((p) => p.product_type)).toEqual(['GAP', 'VSC'])
    const warned = toggleDisclosure(form, 'lower_payment_warning')
    expect(warned.disclosures).toContain('lower_payment_warning')
    expect(toggleDisclosure(warned, 'lower_payment_warning').disclosures).not.toContain('lower_payment_warning')
  })
})
