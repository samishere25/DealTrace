import type { Rule, RuleStage } from '@/types'

/** Where a rule's shown version is in its life, from the backend's version status. */
export function ruleStage(versionStatus: string | null | undefined): RuleStage {
  switch (versionStatus) {
    case undefined:
    case null:
    case 'active':
      return 'active'
    case 'approved':
      return 'scheduled'
    case 'in_review':
    case 'draft':
      return 'review'
    case 'retired':
      return 'retired'
    default:
      return 'rejected'
  }
}

export const STAGE_LABEL: Record<RuleStage, string> = {
  active: 'Active',
  scheduled: 'Approved · starts later',
  review: 'Draft in review',
  rejected: 'Rejected AI draft',
  retired: 'Retired',
}

/** The Rules page tabs: what is in force first, then what is waiting, then the record of rejected drafts. */
export const RULE_TABS = ['active', 'waiting', 'rejected', 'retired', 'all'] as const
export type RuleTab = (typeof RULE_TABS)[number]

export const TAB_LABEL: Record<RuleTab, string> = {
  active: 'Active',
  waiting: 'Waiting',
  rejected: 'Rejected AI drafts',
  retired: 'Retired',
  all: 'All',
}

export function inTab(rule: Pick<Rule, 'stage'>, tab: RuleTab): boolean {
  if (tab === 'all') return true
  if (tab === 'waiting') return rule.stage === 'scheduled' || rule.stage === 'review'
  return rule.stage === tab
}

export function parseRuleTab(raw: string | null): RuleTab {
  return (RULE_TABS as readonly string[]).includes(raw ?? '') ? (raw as RuleTab) : 'active'
}
