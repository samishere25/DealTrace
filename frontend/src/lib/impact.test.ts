import { describe, expect, it } from 'vitest'

import { describeChange } from '@/lib/impact'

const rule = { effective_from: '2026-10-01' }

describe('describeChange', () => {
  it('names the change in a sentence', () => {
    expect(describeChange({ type: 'effective_date', effective_date: '2026-11-01' }, rule)).toBe('Effective date moved from Oct 1, 2026 to Nov 1, 2026.')
    expect(describeChange({ type: 'threshold', threshold_pct: 10 }, rule)).toBe('Threshold made 10% stricter.')
    expect(describeChange({ type: 'threshold', threshold_pct: -5 }, rule)).toBe('Threshold made 5% looser.')
    expect(describeChange({ type: 'threshold', threshold_pct: 0 }, rule)).toBe('Threshold left as it is.')
    expect(describeChange({ type: 'disable' }, rule)).toBe('Rule disabled: it stops flagging deals until it is enabled again.')
  })
})
