import { useSession, type SessionState } from '@/app/session'

/**
 * What each role may do, mirroring backend/app/auth/permissions.py. The API checks every action again; this only
 * decides which buttons are live, so a role that cannot act sees why instead of a refused request.
 *
 * An F&I manager holds some actions for their own rooftops only. They can only open deals of those rooftops, so
 * any deal they see is one they may act on.
 */
export type Action =
  | 'add_finding_notes'
  | 'decide_finding'
  | 'review_rule_versions'
  | 'accept_suggestions'
  | 'change_legal_status'
  | 'add_legal_note'
  | 'pause_rule'
  | 'read_audit'
  | 'administer'

const ALLOWED: Record<Action, readonly string[]> = {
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

/** The sentence shown next to a disabled control. */
export const NOT_ALLOWED: Record<Action, string> = {
  add_finding_notes: "Only a compliance officer or this rooftop's F&I manager can do this.",
  decide_finding: 'Only a compliance officer can decide findings.',
  review_rule_versions: 'Only a compliance officer or a legal reviewer can review rule versions.',
  accept_suggestions: 'Only a compliance officer or a legal reviewer can decide suggestions.',
  change_legal_status: 'Only a legal reviewer can change a legal status.',
  add_legal_note: 'Only a legal reviewer can add a legal note.',
  pause_rule: 'Only a compliance officer can turn rules on or off.',
  read_audit: 'Only an admin, a compliance officer or an auditor can read the audit log.',
  administer: 'Only an admin can do this.',
}

export function can(session: SessionState, action: Action): boolean {
  if (session.status !== 'signed_in') return false
  return session.user.roles.some((r) => ALLOWED[action].includes(r))
}

export function useCan(action: Action): boolean {
  return can(useSession(), action)
}
