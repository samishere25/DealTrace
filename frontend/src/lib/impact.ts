import { formatDate } from '@/lib/format'
import type { ImpactChange, Rule } from '@/types'

/**
 * Wording for "what if this rule changes". The numbers come from the backend's impact check
 * (POST /rules/{id}/impact-check), which counts the deals in the rule's latest impact replay.
 */
export function describeChange(change: ImpactChange, rule: Pick<Rule, 'effective_from'>): string {
  switch (change.type) {
    case 'effective_date':
      return `Effective date moved from ${formatDate(rule.effective_from)} to ${formatDate(change.effective_date ?? rule.effective_from)}.`
    case 'threshold': {
      const pct = change.threshold_pct ?? 0
      return pct === 0 ? 'Threshold left as it is.' : `Threshold made ${Math.abs(pct)}% ${pct > 0 ? 'stricter' : 'looser'}.`
    }
    case 'disable':
      return 'Rule disabled: it stops flagging deals until it is enabled again.'
  }
}
