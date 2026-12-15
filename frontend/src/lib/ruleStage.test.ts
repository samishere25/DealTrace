import { describe, expect, it } from 'vitest'

import { inTab, parseRuleTab, ruleStage } from '@/lib/ruleStage'

describe('rule stage', () => {
  it('maps the version status to a stage', () => {
    expect(['active', 'approved', 'in_review', 'draft', 'rejected', 'retired', undefined].map(ruleStage)).toEqual([
      'active',
      'scheduled',
      'review',
      'review',
      'rejected',
      'retired',
      'active',
    ])
  })

  it('puts scheduled and in-review rules under Waiting, and defaults to Active', () => {
    expect(inTab({ stage: 'scheduled' }, 'waiting') && inTab({ stage: 'review' }, 'waiting')).toBe(true)
    expect(inTab({ stage: 'rejected' }, 'active')).toBe(false)
    expect(inTab({ stage: 'rejected' }, 'all')).toBe(true)
    expect([parseRuleTab(null), parseRuleTab('nope'), parseRuleTab('rejected')]).toEqual(['active', 'active', 'rejected'])
  })
})
