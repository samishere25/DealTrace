import { describe, expect, it } from 'vitest'

import { eventTitle, needsReason } from '@/features/deals/eventText'
import { fixtures as seed } from '@/test/fixtures'
import { heroDeal } from '@/test/hero'

const { deal, events } = heroDeal()
const title = (id: string) => eventTitle(events.find((e) => e.id === id)!, deal)

describe('eventTitle on the hero deal', () => {
  it('writes a title for each event E-1040 to E-1046', () => {
    expect(events.map((e) => eventTitle(e, deal))).toEqual([
      'Quote created — $34,000.00',
      'Price agreed — $34,000.00',
      'Credit approved — 7.9% APR',
      'GAP added — $900.00',
      'Service contract added — $2,400.00',
      'Term changed — 60 → 72 months',
      'Contract signed — $547.26 a month for 72 months',
    ])
  })

  it('knows which events need a reason', () => {
    expect(title('E-1045')).toContain('Term changed')
    expect(events.filter((e) => needsReason(e) && !e.reason).map((e) => e.id)).toEqual(['E-1043', 'E-1044', 'E-1045'])
    expect(needsReason({ type: 'CONTRACT_SIGNED' })).toBe(false)
  })
})

describe('eventTitle for every seeded event', () => {
  it('never prints undefined or NaN', () => {
    for (const e of seed.events) {
      const d = seed.deals.find((x) => x.id === e.deal_id)!
      expect(eventTitle(e, d), e.id).not.toMatch(/undefined|NaN|null/)
    }
  })
})

describe('recorded catalog events from the API', () => {
  const base = { id: 'x', deal_id: 'DT-10482', seq: 9, field: null, old_value: null, new_value: null, actor_id: 'FM-02', reason: null, timestamp: '2026-10-20T17:40:00Z', version_after: 2, hash: 'h', prev_hash: 'p' }

  it('titles events the screens have no special view for, from their payload', () => {
    expect(eventTitle({ ...base, type: 'OTHER', event_type: 'DISCLOSURE_PRESENTED', payload: { disclosure_type: 'addon_not_required' } }, deal)).toBe('Disclosure presented — Add-on not required')
    expect(eventTitle({ ...base, type: 'OTHER', event_type: 'DOWN_PAYMENT_CHANGED', payload: { from: '3500.00', to: '2500.00' } }, deal)).toBe('Down payment changed — $3,500.00 → $2,500.00')
    expect(eventTitle({ ...base, type: 'OTHER', event_type: 'TERMS_ACCEPTED', payload: {} }, deal)).toBe('Terms accepted by the customer')
    expect(eventTitle({ ...base, type: 'OTHER', event_type: 'DEAL_UNWOUND', payload: {} }, deal)).toBe('Deal unwound')
  })

  it('asks for a reason only where the catalog event carries a reason code', () => {
    expect(needsReason({ type: 'OTHER', event_type: 'FEE_CHANGED' })).toBe(true)
    expect(needsReason({ type: 'RATE_CHANGED', event_type: 'RATE_CHANGED' })).toBe(true)
    expect(needsReason({ type: 'PRODUCT_ADDED', event_type: 'PRODUCT_ADDED' })).toBe(false)
    expect(needsReason({ type: 'OTHER', event_type: 'DISCLOSURE_PRESENTED' })).toBe(false)
  })
})
