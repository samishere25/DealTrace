import { describe, expect, it } from 'vitest'

import { buildKpiCards } from '@/features/dashboard/kpis'
import type { DashboardKpis } from '@/types'

// A dashboard summary as GET /dashboard/summary returns it (only the parts the cards read).
const kpis: DashboardKpis = { deals_scanned: 1284, open_findings: 61, high_severity_open: 9, refund_exposure: 48920.4, net_refund_exposure: 30500.1, median_decision_minutes: 192 }
const previous: DashboardKpis = { deals_scanned: 1146, open_findings: 54, high_severity_open: 11, refund_exposure: 43679, net_refund_exposure: 27232, median_decision_minutes: 240 }

describe('buildKpiCards', () => {
  it('formats each number', () => {
    expect(buildKpiCards({ kpis, previous }).map((c) => [c.label, c.value])).toEqual([
      ['Deals scanned (30 days)', '1,284'],
      ['Open findings', '61'],
      ['High severity', '9'],
      ['Refund exposure (net)', '$30,500.10'],
      ['Median time to decision', '3h 12m'],
    ])
  })

  it('shows the net big and the plain sum as the upper bound', () => {
    expect(buildKpiCards({ kpis, previous }).find((c) => c.id === 'refund')?.note).toBe('Upper bound $48,920.40')
  })

  it('compares with the previous period and marks good and bad news', () => {
    const cards = Object.fromEntries(buildKpiCards({ kpis, previous }).map((c) => [c.id, c.change]))
    expect(cards.scanned).toEqual({ text: '+12% vs last 30 days', direction: 'up', tone: 'neutral' })
    expect(cards.open).toEqual({ text: '+7 vs last 30 days', direction: 'up', tone: 'negative' })
    expect(cards.high).toEqual({ text: '−2 vs last 30 days', direction: 'down', tone: 'positive' })
    expect(cards.refund).toEqual({ text: '+12% vs last 30 days', direction: 'up', tone: 'negative' })
    expect(cards.median).toEqual({ text: '−20% vs last 30 days', direction: 'down', tone: 'positive' })
  })

  it('handles no change and no earlier period', () => {
    const k = { deals_scanned: 0, open_findings: 5, high_severity_open: 0, refund_exposure: 0, net_refund_exposure: 0, median_decision_minutes: 60 }
    const cards = buildKpiCards({ kpis: k, previous: { ...k, open_findings: 5 } })
    expect(cards.find((c) => c.id === 'open')?.change).toEqual({ text: 'No change vs last 30 days', direction: 'flat', tone: 'neutral' })
    expect(cards.find((c) => c.id === 'scanned')?.change.text).toBe('No earlier period to compare')
  })
})
