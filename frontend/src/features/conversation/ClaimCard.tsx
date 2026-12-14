import { CircleHelp, Clock, Quote, TriangleAlert, Check } from 'lucide-react'

import { PolicyBadge } from '@/components/common/PolicyBadge'
import { SeverityBadge } from '@/components/common/SeverityBadge'
import { Link } from 'react-router'
import { clockTime } from '@/features/conversation/time'
import type { ClaimVerdict, SpokenClaim } from '@/types'

const VERDICT: Record<ClaimVerdict, { label: string; icon: typeof Check; classes: string; border: string }> = {
  contradicted: {
    label: 'The record disagrees',
    icon: TriangleAlert,
    classes: 'bg-sev-critical/10 text-sev-critical',
    border: 'border-l-sev-critical',
  },
  supported: { label: 'The record agrees', icon: Check, classes: 'bg-sev-low/10 text-sev-low', border: 'border-l-sev-low' },
  unverifiable: {
    label: 'A reviewer decides',
    icon: CircleHelp,
    classes: 'bg-sev-medium/10 text-sev-medium',
    border: 'border-l-sev-medium',
  },
}

const SPEAKER: Record<string, string> = { fi_manager: 'F&I manager', customer: 'Customer', unknown: 'Unattributed' }

/** One spoken claim: what was said, what the deal says, and which it is. */
export function ClaimCard({ claim }: { claim: SpokenClaim }) {
  const v = VERDICT[claim.verdict]
  const Icon = v.icon
  return (
    <div className={`rounded-lg border border-l-2 bg-card p-4 ${v.border}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`inline-flex h-5 items-center gap-1.5 rounded-md px-2 text-xs leading-4 font-medium whitespace-nowrap ${v.classes}`}>
          <Icon className="size-3" aria-hidden="true" />
          {v.label}
        </span>
        {claim.verdict === 'contradicted' && <SeverityBadge severity={claim.severity} />}
        <PolicyBadge lane={claim.lane} />
        <span className="font-mono text-[11px] leading-4 text-text-muted">{claim.claim_type}</span>
        <span className="ml-auto flex items-center gap-2 text-[13px] leading-[18px] text-text-muted">
          {claim.quote_time_s !== null && (
            <span className="inline-flex items-center gap-1 font-mono text-xs" title="When it was said, from the start of the recording">
              <Clock className="size-3" aria-hidden="true" />
              {clockTime(claim.quote_time_s)}
            </span>
          )}
          {SPEAKER[claim.speaker] ?? claim.speaker}
        </span>
      </div>

      <blockquote className="mt-3 flex gap-2 border-l-2 pl-3 text-[15px] leading-6">
        <Quote className="mt-1 size-3 shrink-0 text-text-muted" aria-hidden="true" />
        <span>{claim.quote}</span>
      </blockquote>

      <dl className="mt-3 grid gap-x-6 gap-y-1 text-[13px] leading-[18px] sm:grid-cols-2">
        {claim.spoken_value && (
          <div className="flex gap-2">
            <dt className="text-text-muted">Said</dt>
            <dd className="font-mono">{claim.spoken_value}</dd>
          </div>
        )}
        {claim.record_value && (
          <div className="flex gap-2">
            <dt className="text-text-muted">The deal records</dt>
            <dd className="font-medium">{claim.record_value}</dd>
          </div>
        )}
      </dl>

      <p className="mt-2 text-[13px] leading-[18px] text-text-muted">{claim.explanation}</p>

      {claim.verdict === 'contradicted' && (
        <p className="mt-3 border-t pt-2 text-[13px] leading-[18px]">
          <span className="font-medium">{claim.label}</span>
          {claim.rule_key && (
            <>
              {' · '}
              <Link to={`/rules/${claim.rule_key}/blast-radius`} className="font-mono text-xs hover:underline">
                {claim.rule_key}
              </Link>
            </>
          )}
          {claim.citation && <span className="text-text-muted"> · {claim.citation}</span>}
        </p>
      )}
    </div>
  )
}
