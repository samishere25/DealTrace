import { describe, expect, it } from 'vitest'

import { hasRole, type SessionState, type SessionUser } from '@/app/session'

function signedIn(roles: string[]): SessionState {
  const user = { id: 'u-1', name: 'Alex Morgan', email: 'alex.morgan@harborline.example', roles } as unknown as SessionUser
  return { status: 'signed_in', user, signed_in_at: '2026-12-04T10:00:00Z' }
}

describe('hasRole', () => {
  it('is true only when the signed-in user holds the role', () => {
    expect(hasRole(signedIn(['admin']), 'admin')).toBe(true)
    expect(hasRole(signedIn(['compliance_officer']), 'admin')).toBe(false)
    expect(hasRole(signedIn([]), 'admin')).toBe(false)
  })

  it('is false while restoring or signed out', () => {
    expect(hasRole({ status: 'restoring' }, 'admin')).toBe(false)
    expect(hasRole({ status: 'signed_out' }, 'admin')).toBe(false)
  })
})
