import { describe, expect, it } from 'vitest'

import { can, type Action } from '@/app/permissions'
import type { SessionState } from '@/app/session'

function as(role: string): SessionState {
  return {
    status: 'signed_in',
    signed_in_at: '2026-12-06T10:00:00Z',
    user: { id: 'u1', name: 'Demo', role, email: `${role}@harborline.example`, initials: 'DM', roles: [role] },
  }
}

// The same table as backend/app/auth/permissions.py.
const EXPECTED: Record<Action, string[]> = {
  add_finding_notes: ['compliance_officer', 'fi_manager'],
  decide_finding: ['compliance_officer'],
  review_rule_versions: ['compliance_officer', 'legal_reviewer'],
  accept_suggestions: ['compliance_officer', 'legal_reviewer'],
  change_legal_status: ['legal_reviewer'],
  add_legal_note: ['legal_reviewer'],
  pause_rule: ['compliance_officer'],
  read_audit: ['admin', 'compliance_officer', 'auditor'],
  administer: ['admin'],
}
const ROLES = ['admin', 'compliance_officer', 'legal_reviewer', 'auditor', 'fi_manager']

describe('can', () => {
  for (const [action, allowed] of Object.entries(EXPECTED) as [Action, string[]][]) {
    it(`${action}: only ${allowed.join(', ')}`, () => {
      for (const role of ROLES) expect(can(as(role), action)).toBe(allowed.includes(role))
    })
  }

  it('allows nothing when signed out', () => {
    expect(can({ status: 'signed_out' }, 'decide_finding')).toBe(false)
  })
})
