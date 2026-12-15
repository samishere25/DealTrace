import { describe, expect, it } from 'vitest'

import { groupActivity } from '@/features/dashboard/activity'
import type { ActivityItem } from '@/types'

const item = (id: string, text: string, actor = 'Priya Shah'): ActivityItem => ({
  id,
  timestamp: '2026-12-15T15:20:00Z',
  actor_id: 'u',
  actor_name: actor,
  kind: 'deal',
  text,
  href: '/deals/DT-10482',
})

describe('groupActivity', () => {
  it('folds back-to-back repeats and keeps the newest', () => {
    const rows = groupActivity([item('1', 'ran the pre-sign check'), item('2', 'ran the pre-sign check'), item('3', 'exported the evidence pack'), item('4', 'ran the pre-sign check')], 8)
    expect(rows.map((r) => [r.item.id, r.count])).toEqual([
      ['1', 2],
      ['3', 1],
      ['4', 1],
    ])
  })

  it('keeps different people apart and stops at the limit', () => {
    const rows = groupActivity([item('1', 'x'), item('2', 'x', 'AI agent'), item('3', 'y'), item('4', 'z')], 2)
    expect(rows.map((r) => r.item.id)).toEqual(['1', '2'])
  })
})
