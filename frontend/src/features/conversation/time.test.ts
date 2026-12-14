import { describe, expect, it } from 'vitest'

import { clockTime } from '@/features/conversation/time'

describe('clockTime', () => {
  it('reads like the recording player', () => {
    expect(clockTime(4)).toBe('00:04')
    expect(clockTime(135.6)).toBe('02:15')
    expect(clockTime(3735)).toBe('1:02:15')
  })
})
