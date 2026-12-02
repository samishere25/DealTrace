import type { SyntheticJob, SyntheticJobParams } from '@/types'

/**
 * Settings and steps for the synthetic data job. The backend generator (app/dms_sim) builds the deals from the
 * calibrated dataset spec; these settings scale its deal mix, and the same settings and seed give the same deals.
 */

/** The job's stages as the worker reports them, in order. */
export const SYNTHETIC_STEPS = [
  { key: 'generating deals', label: 'Generating deals and planting issues' },
  { key: 'posting events', label: 'Posting events through ingestion' },
  { key: 'writing the answer key', label: 'Writing the answer key' },
  { key: 'scoring the detectors', label: 'Scoring every active rule' },
] as const

/** Index of the step a job is on (queued counts as the first step). */
export function stepIndexAt(job: Pick<SyntheticJob, 'stage' | 'status'>): number {
  if (job.status === 'completed') return SYNTHETIC_STEPS.length
  const i = SYNTHETIC_STEPS.findIndex((s) => s.key === job.stage)
  return i === -1 ? 0 : i
}

/** The calibrated mix of the dataset spec: 1.55 products per deal, VSC 45%, GAP 39%, about 10.5% of deals with an issue. */
export const SYNTHETIC_DEFAULTS: Omit<SyntheticJobParams, 'detectors'> = {
  deal_count: 300,
  products_per_deal: 1.55,
  vsc_rate: 0.45,
  gap_rate: 0.39,
  issue_rate: 0.105,
  seed: 42,
}

export const SYNTHETIC_LIMITS = {
  deal_count: { min: 50, max: 2000, step: 50 },
  products_per_deal: { min: 0.5, max: 3, step: 0.05 },
  rate: { min: 0, max: 1, step: 0.01 },
  issue_rate: { min: 0.02, max: 0.5, step: 0.005 },
} as const
