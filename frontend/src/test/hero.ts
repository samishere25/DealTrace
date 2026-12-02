import { fixtures } from '@/test/fixtures'
import type { Deal, DealEvent } from '@/types'

/** The hero deal DT-10482 and its events, from the test fixtures. */
export function heroDeal(): { deal: Deal; events: DealEvent[] } {
  const deal = fixtures.deals.find((d) => d.id === 'DT-10482')
  if (!deal) throw new Error('Hero deal DT-10482 is missing from the fixtures')
  const events = fixtures.events.filter((e) => e.deal_id === deal.id)
  return { deal, events }
}

export function version(deal: Deal, n: number) {
  const v = deal.versions.find((x) => x.version === n)
  if (!v) throw new Error(`${deal.id} has no v${n}`)
  return v
}
