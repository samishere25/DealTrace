import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheck, CircleX, LoaderCircle, Radar } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { INBOX_KEY } from '@/features/inbox/hooks'
import { reasonText } from '@/features/inbox/reasons'
import { api } from '@/lib/api'
import { formatDateTime } from '@/lib/format'
import type * as G from '@/types/api.gen'

const KEY = ['regwatch-demo'] as const

/**
 * Run RegWatch on screen. One click sends the next tracked law section that has no draft yet through the real
 * pipeline: the model drafts a rule card, the checks run, and the result lands in this inbox. A person still decides.
 */
export function RegWatchDemoButton() {
  const queryClient = useQueryClient()
  const status = useQuery({
    queryKey: KEY,
    queryFn: api.regwatchDemoStatus,
    refetchInterval: (q) => (q.state.data?.last?.state === 'drafting' ? 2000 : false),
  })
  const run = useMutation({
    mutationFn: api.runRegwatchDemo,
    onSuccess: (r) => {
      toast.info(`RegWatch picked up ${r.section_ref} of ${r.citation ?? r.document}. The AI is drafting a rule card.`)
      void queryClient.invalidateQueries({ queryKey: KEY })
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not start RegWatch. Try again.'),
  })
  const drafting = status.data?.last?.state === 'drafting'
  const left = status.data?.remaining ?? 0
  return (
    <div className="flex flex-col items-end gap-1">
      <Button onClick={() => run.mutate()} disabled={run.isPending || drafting || !status.data || left === 0}>
        {run.isPending || drafting ? <LoaderCircle className="animate-spin" /> : <Radar />}
        {drafting ? 'RegWatch is drafting' : 'Run RegWatch'}
      </Button>
      {status.data && (
        <span className="text-xs leading-4 text-text-muted">
          {left === 0 ? 'Every tracked law section has a draft' : `${left} tracked law section${left === 1 ? '' : 's'} not drafted yet`}
        </span>
      )}
    </div>
  )
}

function Step({ done, busy, failed, children }: { done: boolean; busy?: boolean; failed?: boolean; children: React.ReactNode }) {
  return (
    <li className="flex items-start gap-2">
      {busy ? (
        <LoaderCircle className="mt-0.5 size-4 shrink-0 animate-spin text-brand" aria-hidden="true" />
      ) : failed ? (
        <CircleX className="mt-0.5 size-4 shrink-0 text-sev-critical" aria-hidden="true" />
      ) : (
        <CircleCheck className={`mt-0.5 size-4 shrink-0 ${done ? 'text-success' : 'text-text-muted'}`} aria-hidden="true" />
      )}
      <span className="min-w-0 text-sm leading-5 text-text">{children}</span>
    </li>
  )
}

/** The last run, step by step, so the audience sees what RegWatch did and where the draft went. */
export function RegWatchDemoRun() {
  const queryClient = useQueryClient()
  const status = useQuery({ queryKey: KEY, queryFn: api.regwatchDemoStatus })
  const last: G.DemoRunLast | null | undefined = status.data?.last
  const prev = useRef(last?.state)
  useEffect(() => {
    if (prev.current === 'drafting' && last && last.state !== 'drafting') {
      void queryClient.invalidateQueries({ queryKey: INBOX_KEY })
      if (last.state === 'waiting') toast.success(`New draft waiting for your decision: ${last.rule_key ?? last.section_ref}`)
      else if (last.state === 'closed') toast.info('The checks closed the draft automatically. See why below.')
    }
    prev.current = last?.state
  }, [last, queryClient])
  if (!last) return null
  const drafting = last.state === 'drafting'
  return (
    <section aria-label="Last RegWatch run" className="mb-4 rounded-lg border bg-card p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm leading-5 font-semibold text-text">Last RegWatch run</h2>
        <span className="text-xs leading-4 text-text-muted">{formatDateTime(last.queued_at)}</span>
      </div>
      <ol className="mt-3 space-y-2">
        <Step done>
          Law text found: <span className="font-mono text-xs">{last.section_ref}</span> ({last.document}), official text stored by RegWatch
        </Step>
        <Step done={!drafting && last.state !== 'failed'} busy={drafting} failed={last.state === 'failed'}>
          {drafting
            ? 'The AI is reading the section and drafting a rule card…'
            : last.state === 'failed'
              ? `No draft: ${last.reason ?? 'the model did not answer'}`
              : (
                  <>
                    AI drafted <span className="font-mono text-xs">{last.rule_key}</span>
                    {last.rule_title ? `: ${last.rule_title}` : ''}
                  </>
                )}
        </Step>
        {!drafting && last.state !== 'failed' && (
          <Step done={last.state !== 'closed'} failed={last.state === 'closed'}>
            {last.state === 'closed' ? (
              <>
                {reasonText(last.reason)}{' '}
                <span className="text-text-muted">Nothing went live; the draft is kept on the Rejected AI drafts tab.</span>
              </>
            ) : last.state === 'waiting' ? (
              <>Checks passed (schema, quote, backtest). Waiting for a reviewer: nothing takes effect until a person decides.</>
            ) : (
              <>A reviewer has decided this draft.</>
            )}
          </Step>
        )}
      </ol>
      {last.version_id && !drafting && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="secondary" size="sm" asChild>
            <Link to={`/inbox/versions/${last.version_id}`}>{last.state === 'waiting' ? 'Review the draft' : 'Open the draft'}</Link>
          </Button>
          {last.state === 'closed' && (
            <Button variant="ghost" size="sm" asChild>
              <Link to="/inbox?type=rejected_draft">Rejected AI drafts</Link>
            </Button>
          )}
        </div>
      )}
    </section>
  )
}
