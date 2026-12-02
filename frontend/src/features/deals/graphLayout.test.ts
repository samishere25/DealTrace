import { describe, expect, it } from 'vitest'

import { NODE_POSITIONS, defaultGraphPair, formatNodeValue, nodeData } from '@/features/deals/graphLayout'
import type { DealVersion, GraphEdge, GraphNode, GraphNodeId, GraphValues } from '@/types'
import { fixtures as seed } from '@/test/fixtures'
import { heroDeal, version } from '@/test/hero'

const { deal } = heroDeal()

// The dependency graph as GET /deals/{id}/dependency-graph returns it.
const GRAPH_NODES: GraphNode[] = [
  { id: 'vehicle_price', label: 'Vehicle price', kind: 'input', unit: 'money' },
  { id: 'down_payment', label: 'Down payment', kind: 'input', unit: 'money' },
  { id: 'products', label: 'Products', kind: 'input', unit: 'money' },
  { id: 'apr', label: 'APR', kind: 'input', unit: 'percent' },
  { id: 'term_months', label: 'Term', kind: 'input', unit: 'months' },
  { id: 'amount_financed', label: 'Amount financed', kind: 'derived', unit: 'money' },
  { id: 'monthly_payment', label: 'Monthly payment', kind: 'derived', unit: 'money' },
  { id: 'total_of_payments', label: 'Total of payments', kind: 'derived', unit: 'money' },
]
const GRAPH_EDGES: GraphEdge[] = [
  { from: 'vehicle_price', to: 'amount_financed' },
  { from: 'down_payment', to: 'amount_financed' },
  { from: 'products', to: 'amount_financed' },
  { from: 'amount_financed', to: 'monthly_payment' },
  { from: 'apr', to: 'monthly_payment' },
  { from: 'term_months', to: 'monthly_payment' },
  { from: 'monthly_payment', to: 'total_of_payments' },
  { from: 'term_months', to: 'total_of_payments' },
]

function values(v: DealVersion): GraphValues {
  return {
    vehicle_price: v.vehicle_price,
    down_payment: v.down_payment,
    products: v.products.reduce((s, p) => s + p.price, 0),
    apr: v.apr,
    term_months: v.term_months,
    amount_financed: v.amount_financed,
    monthly_payment: v.monthly_payment,
    total_of_payments: v.total_of_payments,
  }
}

describe('graph layout', () => {
  it('places every node and flows left to right along every edge', () => {
    expect(Object.keys(NODE_POSITIONS).sort()).toEqual(GRAPH_NODES.map((n) => n.id).sort())
    for (const e of GRAPH_EDGES) expect(NODE_POSITIONS[e.to].x, `${e.from} -> ${e.to}`).toBeGreaterThan(NODE_POSITIONS[e.from].x)
  })

  it('does not overlap two nodes', () => {
    const spots = Object.values(NODE_POSITIONS).map((p) => `${p.x}:${p.y}`)
    expect(new Set(spots).size).toBe(spots.length)
  })
})

describe('node data for v2 to v3 on DT-10482', () => {
  const before = values(version(deal, 2))
  const after = values(version(deal, 3))
  const changed = new Set(GRAPH_NODES.map((n) => n.id).filter((id) => before[id] !== after[id])) as Set<GraphNodeId>
  const data = (id: string) => nodeData(GRAPH_NODES.find((n) => n.id === id)!, before, after, changed)

  it('marks term, payment and total as changed with old and new values', () => {
    expect(data('term_months')).toMatchObject({ changed: true, before: '60 months', after: '72 months' })
    expect(data('monthly_payment')).toMatchObject({ changed: true, before: '$633.15', after: '$547.26' })
    expect(data('total_of_payments')).toMatchObject({ changed: true, before: '$37,989.25', after: '$39,402.96' })
  })

  it('leaves price, down payment, products, APR and amount financed unchanged', () => {
    for (const id of ['vehicle_price', 'down_payment', 'products', 'apr', 'amount_financed']) expect(data(id).changed, id).toBe(false)
  })
})

describe('defaultGraphPair', () => {
  it('opens on the last step that changed something: v2 to v3 for the hero deal', () => {
    expect(defaultGraphPair(deal.versions)).toEqual([2, 3])
  })
  it('falls back to first and last for a deal that never changed', () => {
    const same = seed.deals.find((d) => d.versions.length === 1) ?? { versions: [deal.versions[3]!] }
    expect(defaultGraphPair(same.versions).length).toBe(2)
  })
  it('formats values by unit', () => {
    expect(formatNodeValue({ unit: 'money' }, 1234.5)).toBe('$1,234.50')
    expect(formatNodeValue({ unit: 'percent' }, 7.9)).toBe('7.9%')
    expect(formatNodeValue({ unit: 'months' }, 72)).toBe('72 months')
  })
})
