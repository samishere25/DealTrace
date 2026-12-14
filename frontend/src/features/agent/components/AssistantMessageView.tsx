import { Check, LoaderCircle, RotateCcw, ThumbsDown, ThumbsUp } from 'lucide-react'
import { toast } from 'sonner'

import { useCan } from '@/app/permissions'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { Button } from '@/components/ui/button'
import { AssistantMarkdown } from '@/features/agent/components/AssistantMarkdown'
import { formatLatency, toolLabel } from '@/features/agent/toolLabels'
import type { AssistantMessage } from '@/features/agent/useAssistant'
import { decisionConfig } from '@/features/queue/decisions'
import type { SuggestedActionTarget } from '@/features/agent/actions'
import { cn } from '@/lib/utils'
import type { DecisionAction } from '@/types'

interface Props {
  message: AssistantMessage
  /** Null in Ask DealTrace (the group assistant). */
  dealId: string | null
  /** Suggested-action buttons, shown under the case summary once it has finished. */
  targets: SuggestedActionTarget[]
  onNavigate: () => void
  onRegenerate: () => void
  onFeedback: (value: 'up' | 'down') => void
  onDecide: (findingId: string, action: DecisionAction) => void
}

/** One assistant answer: live tool steps, streamed text, then tools used, response time, feedback and actions. */
export function AssistantMessageView({ message, dealId, targets, onNavigate, onRegenerate, onFeedback, onDecide }: Props) {
  const done = message.status === 'done'
  const canDecide = useCan('decide_finding')
  return (
    <article className="space-y-2" aria-label={message.kind === 'summary' ? 'Case summary' : 'Assistant answer'} aria-busy={!done}>
      {message.steps.length > 0 && (
        <ul role="status" aria-label="Steps" className="space-y-1">
          {message.steps.map((s, i) => (
            <li key={`${i}-${s.name}`} className="flex items-center gap-2 text-xs leading-4 text-text-muted">
              {s.done ? <Check className="size-3.5 text-success" aria-label="Done" /> : <LoaderCircle className="size-3.5 animate-spin" aria-label="Working" />}
              {s.label}
            </li>
          ))}
        </ul>
      )}

      {message.text && <AssistantMarkdown text={message.text} dealId={dealId} onNavigate={onNavigate} />}

      {message.status === 'error' && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-md border border-sev-high/20 bg-sev-high/10 px-3 py-2">
          <p className="text-xs leading-4 text-text">{message.error}</p>
          <Button variant="secondary" size="xs" onClick={onRegenerate}>
            <RotateCcw />
            Retry
          </Button>
        </div>
      )}

      {done && (
        <>
          {targets.length > 0 && (
            <div className="border-t pt-3">
              <p className="text-xs leading-4 font-medium text-text-muted">Suggested actions</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {targets.map((t) => {
                  const cfg = decisionConfig(t.action)
                  const Icon = cfg.icon
                  return (
                    <Button key={`${t.finding.id}-${t.action}`} variant="secondary" size="sm" title={t.text} disabled={!canDecide} onClick={() => onDecide(t.finding.id, t.action)}>
                      <Icon />
                      {cfg.label} · {t.finding.id}
                    </Button>
                  )
                })}
              </div>
              {!canDecide && <NoPermissionNote action="decide_finding" className="mt-2" />}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t pt-2">
            {message.tools_used.length > 0 && (
              <ul className="flex flex-wrap items-center gap-1" aria-label="Tools used">
                {message.tools_used.map((t) => (
                  <li key={t} className="rounded-md border bg-card px-1.5 text-xs leading-5 text-text-muted">
                    {toolLabel(t)}
                  </li>
                ))}
              </ul>
            )}
            {message.latency_ms !== undefined && <span className="text-xs leading-4 text-text-muted tabular-nums">Responded in {formatLatency(message.latency_ms)}</span>}
            <span className="ml-auto flex items-center gap-1">
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label="Helpful"
                aria-pressed={message.feedback === 'up'}
                className={cn(message.feedback === 'up' && 'bg-brand-subtle text-brand')}
                onClick={() => {
                  onFeedback('up')
                  toast.success('Noted as helpful for this session')
                }}
              >
                <ThumbsUp />
              </Button>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label="Not helpful"
                aria-pressed={message.feedback === 'down'}
                className={cn(message.feedback === 'down' && 'bg-brand-subtle text-brand')}
                onClick={() => {
                  onFeedback('down')
                  toast.success('Noted as not helpful for this session')
                }}
              >
                <ThumbsDown />
              </Button>
              <Button variant="ghost" size="xs" onClick={onRegenerate}>
                <RotateCcw />
                Regenerate
              </Button>
            </span>
          </div>
        </>
      )}
    </article>
  )
}
