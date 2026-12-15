import type { ActivityItem } from '@/types'

/** One feed row: an activity item and how many times it repeated back to back. */
export interface ActivityGroup {
  item: ActivityItem
  count: number
}

/**
 * Folds runs of the same thing by the same person ("ran the pre-sign check on DT-10482" six times in a row) into one
 * row with a count, keeping the newest. Items arrive newest first. At most `limit` rows.
 */
export function groupActivity(items: readonly ActivityItem[], limit: number): ActivityGroup[] {
  const out: ActivityGroup[] = []
  for (const item of items) {
    const last = out[out.length - 1]
    if (last && last.item.actor_name === item.actor_name && last.item.text === item.text && last.item.href === item.href) {
      last.count += 1
      continue
    }
    if (out.length === limit) break
    out.push({ item, count: 1 })
  }
  return out
}
