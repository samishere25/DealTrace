/**
 * Fixed inputs for unit tests of the pure screen logic (finance, diff, exposure, finding and event text). A frozen
 * copy of the old prototype seed: 28 deals with their versions, events, findings and benefit checks. The app never
 * reads these; at runtime every screen reads the DealTrace API.
 */
import agentSummaries from './fixtures/agent_summaries.json'
import benefitChecks from './fixtures/benefit_checks.json'
import deals from './fixtures/deals.json'
import events from './fixtures/events.json'
import findings from './fixtures/findings.json'
import metrics from './fixtures/metrics.json'
import type { BenefitCheck, Deal, DealEvent, Finding, Metrics } from '@/types'

/** A pre-written case summary in the old seed: what the assistant suggested for a deal. */
export interface SummaryFixture {
  deal_id: string
  summary: string
  key_points: string[]
  suggested_actions: string[]
  tools_used: string[]
  generated_at: string
}

export const fixtures = {
  deals: deals as unknown as Deal[],
  events: events as unknown as DealEvent[],
  findings: findings as unknown as Finding[],
  benefit_checks: benefitChecks as unknown as BenefitCheck[],
  agent_summaries: agentSummaries as SummaryFixture[],
  metrics: metrics as unknown as Metrics,
}
