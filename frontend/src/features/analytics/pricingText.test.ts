import { describe, expect, it } from 'vitest'

import { aboveMedianMultiple, jitterFor, parsePricingProduct, pricingSentence } from '@/features/analytics/pricingText'
import type { PriceStats, PricingPoint, ProductCode } from '@/types'

// Prices as GET /analytics/pricing-dispersion returns them (is_outlier comes from the backend's outlier model).
function point(deal_id: string, product_code: ProductCode, price: number, is_outlier = false): PricingPoint {
  return { deal_id, dealer_id: 'd-sj', product_code, price, segment: 'compact_suv', is_outlier }
}

function stats(points: PricingPoint[]): PriceStats {
  const p = points.map((x) => x.price).sort((a, b) => a - b)
  const median = p.length % 2 ? p[(p.length - 1) / 2]! : (p[p.length / 2 - 1]! + p[p.length / 2]!) / 2
  return { count: p.length, min: p[0] ?? 0, p25: 0, median, p75: 0, max: p.at(-1) ?? 0, outliers: points.filter((x) => x.is_outlier).length }
}

const GAP = [point('DT-1', 'GAP', 606), point('DT-2', 'GAP', 850), point('DT-3', 'GAP', 900), point('DT-4', 'GAP', 1000), point('DT-5', 'GAP', 1595, true), point('DT-6', 'GAP', 2231.5, true)]
const TIRE = [point('DT-7', 'TIRE_WHEEL', 510), point('DT-8', 'TIRE_WHEEL', 700), point('DT-9', 'TIRE_WHEEL', 1890.3, true)]

describe('pricing sentence from the data', () => {
  it('names the range and the deals above 1.5× the median', () => {
    expect(pricingSentence({ product_code: 'GAP', points: GAP, overall: stats(GAP) })).toBe('GAP prices range from $606.00 to $2,231.50; 2 deals are above 1.5× the median.')
    expect(pricingSentence({ product_code: 'TIRE_WHEEL', points: TIRE, overall: stats(TIRE) })).toBe('Tire and wheel prices range from $510.00 to $1,890.30; 1 deal is above 1.5× the median.')
  })

  it('the deals above 1.5× the median are the flagged outliers in this data', () => {
    for (const pts of [GAP, TIRE]) {
      expect(aboveMedianMultiple(pts, stats(pts).median).map((p) => p.deal_id).sort()).toEqual(pts.filter((p) => p.is_outlier).map((p) => p.deal_id).sort())
    }
  })

  it('handles an empty selection', () => {
    expect(pricingSentence({ product_code: 'GAP', points: [], overall: { count: 0, min: 0, p25: 0, median: 0, p75: 0, max: 0, outliers: 0 } })).toBe('No GAP prices are recorded for this selection.')
  })
})

describe('helpers', () => {
  it('defaults to GAP for an unknown product', () => {
    expect(parsePricingProduct('VSC')).toBe('VSC')
    expect(parsePricingProduct('PAINT_FABRIC')).toBe('GAP')
    expect(parsePricingProduct(null)).toBe('GAP')
  })

  it('jitter is stable and inside the band', () => {
    expect(jitterFor('DT-10927')).toBe(jitterFor('DT-10927'))
    for (const id of ['DT-1', 'DT-10482', 'DT-99999']) {
      expect(jitterFor(id)).toBeGreaterThanOrEqual(-0.5)
      expect(jitterFor(id)).toBeLessThan(0.5)
    }
  })
})
