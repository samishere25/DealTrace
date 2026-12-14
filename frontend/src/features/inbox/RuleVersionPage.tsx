import { CircleAlert, GitCompareArrows } from 'lucide-react'
import { useState } from 'react'
import { useParams } from 'react-router'

import { useCan } from '@/app/permissions'
import { useUsers } from '@/app/queries'
import { ErrorState } from '@/components/common/ErrorState'
import { MonoId } from '@/components/common/MonoId'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { PageHeader } from '@/components/common/PageHeader'
import { SectionCard } from '@/components/common/SectionCard'
import { FieldsSkeleton, SkeletonCard } from '@/components/common/skeletons'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { CommentDialog, type CommentRequest } from '@/features/inbox/components/CommentDialog'
import { useDecideVersion, useRuleVersion } from '@/features/inbox/hooks'
import type { VersionDecision } from '@/lib/api'
import { formatDate, formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { CitationOut, RuleVersionOut, RunOut } from '@/types/api.gen'

const VERIFICATION: Record<string, { label: string; tone: string }> = {
  verified: { label: 'Quote verified', tone: 'border-success/30 bg-success/10 text-success' },
  mismatch: { label: 'Quote not found in the law', tone: 'border-sev-critical/30 bg-sev-critical/10 text-sev-critical' },
  pending: { label: 'Not checked yet', tone: 'text-text-muted' },
}

function humanize(code: string): string {
  const t = code.replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

function str(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v : null
}

/** The law text of a citation with the quoted words highlighted. */
function Citation({ c }: { c: CitationOut }) {
  const v = VERIFICATION[c.verification] ?? { label: humanize(c.verification), tone: 'text-text-muted' }
  const text = c.section_text
  const hasSpan = text !== null && text !== undefined && c.highlight_start != null && c.highlight_end != null
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] leading-[18px] font-medium text-text">
          {c.document ?? 'Source'} {c.section_ref ?? ''}
        </span>
        <span className={cn('rounded-md border px-1.5 text-xs leading-5', v.tone)}>{v.label}</span>
      </div>
      {hasSpan ? (
        <p className="mt-2 max-h-56 overflow-y-auto rounded-md border bg-app p-3 text-[13px] leading-5 whitespace-pre-wrap text-text">
          {text.slice(0, c.highlight_start ?? 0)}
          <mark className="rounded-sm bg-brand-subtle px-0.5 text-text ring-1 ring-brand/30">{text.slice(c.highlight_start ?? 0, c.highlight_end ?? 0)}</mark>
          {text.slice(c.highlight_end ?? 0)}
        </p>
      ) : (
        <blockquote className="mt-2 border-l-2 border-brand/40 pl-3 text-[13px] leading-5 text-text">{c.quoted_text}</blockquote>
      )}
    </li>
  )
}

function RunRow({ run }: { run: RunOut }) {
  const summary = Object.entries(run.summary ?? {}).filter(([, v]) => typeof v === 'number' || typeof v === 'string' || typeof v === 'boolean')
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-2 text-[13px] leading-[18px]">
        <span className="font-medium text-text">{humanize(run.kind)}</span>
        <span className={cn('rounded-md border px-1.5 text-xs leading-5', run.status === 'passed' || run.status === 'succeeded' ? 'border-success/30 text-success' : run.status === 'failed' ? 'border-sev-critical/30 text-sev-critical' : 'text-text-muted')}>
          {humanize(run.status)}
        </span>
        {run.finished_at && <span className="text-xs leading-4 text-text-muted">{formatDateTime(run.finished_at)}</span>}
      </div>
      {summary.length > 0 && (
        <dl className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs leading-4">
          {summary.slice(0, 8).map(([k, val]) => (
            <div key={k} className="flex gap-1">
              <dt className="text-text-muted">{humanize(k)}</dt>
              <dd className="font-medium text-text tabular-nums">{String(val)}</dd>
            </div>
          ))}
        </dl>
      )}
    </li>
  )
}

function VersionBody({ v }: { v: RuleVersionOut }) {
  const { data: users } = useUsers()
  const name = (id: string | null) => (id ? (users?.find((u) => u.id === id)?.name ?? 'DealTrace') : '—')
  const card = v.card
  const finding = (card.finding ?? {}) as Record<string, unknown>
  const impact = v.validation.filter((r) => r.kind === 'impact_replay').at(-1)

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="flex min-w-0 flex-col gap-4">
        {v.activation_error && (
          <div role="alert" className="flex items-start gap-3 rounded-lg border border-sev-high/30 bg-sev-high/10 p-3 text-[13px] leading-5 text-text">
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-sev-high" aria-hidden="true" />
            {v.activation_error}
          </div>
        )}
        {v.rejected_reason && (
          <div role="status" className="rounded-lg border border-sev-high/30 bg-sev-high/10 p-3 text-[13px] leading-5 text-text">
            <span className="font-medium">Returned:</span> {v.rejected_reason}
          </div>
        )}

        <SectionCard title="Rule card" description="What the check does, as the reviewer approves it">
          <h2 className="text-sm leading-5 font-medium text-text">{str(card.title) ?? v.rule_key}</h2>
          {str(card.summary) && <p className="mt-1 text-[13px] leading-5 text-text">{str(card.summary)}</p>}
          <dl className="mt-3 grid gap-x-6 gap-y-1 text-xs leading-4 sm:grid-cols-2">
            {[
              ['Severity', str(card.severity)],
              ['Finding label', str(finding.label)],
              ['Effective', `${formatDate(v.effective_from)}${v.effective_to ? ` to ${formatDate(v.effective_to)}` : ''}`],
              ['Origin', humanize(v.origin)],
            ].map(([k, val]) => (
              <div key={k} className="flex gap-1.5">
                <dt className="text-text-muted">{k}</dt>
                <dd className="text-text">{val ?? '—'}</dd>
              </div>
            ))}
          </dl>
          <details className="mt-3">
            <summary className="cursor-pointer text-xs leading-4 text-brand">Show the full card</summary>
            <pre className="mt-2 max-h-80 overflow-auto rounded-md border bg-app p-3 font-mono text-xs leading-5 text-text">{JSON.stringify(card, null, 2)}</pre>
          </details>
        </SectionCard>

        <SectionCard title="Law text" description="The sections the card cites, with the quoted words highlighted. Not legal advice.">
          {v.citations.length === 0 ? (
            <p className="text-[13px] leading-[18px] text-text-muted">This version cites no law text.</p>
          ) : (
            <ul className="-my-3 divide-y">
              {v.citations.map((c, i) => (
                <Citation key={`${c.section_ref ?? ''}-${i}`} c={c} />
              ))}
            </ul>
          )}
        </SectionCard>

        <SectionCard title="Tests" description="Deals the card must fire on, or must not" flush={v.tests.length > 0}>
          {v.tests.length === 0 ? (
            <p className="text-[13px] leading-[18px] text-text-muted">No tests are stored for this version.</p>
          ) : (
            <Table aria-label="Rule tests">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Test</TableHead>
                  <TableHead className="px-2">Given</TableHead>
                  <TableHead className="px-4">Expected</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {v.tests.map((t) => (
                  <TableRow key={t.name}>
                    <TableCell className="px-4 font-mono text-xs">{t.name}</TableCell>
                    <TableCell className="px-2 text-xs whitespace-normal text-text-muted">{t.given ?? '—'}</TableCell>
                    <TableCell className="px-4">{humanize(t.expected)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </SectionCard>
      </div>

      <div className="flex flex-col gap-4 lg:self-start">
        <SectionCard title="Details">
          <dl className="space-y-1.5 text-xs leading-4">
            {[
              ['Rule', v.rule_key],
              ['Version', `v${v.version_no}`],
              ['Status', humanize(v.status)],
              ['Drafted by', name(v.created_by)],
              ['Approved by', v.approved_by ? `${name(v.approved_by)}${v.approved_at ? `, ${formatDateTime(v.approved_at)}` : ''}` : '—'],
            ].map(([k, val]) => (
              <div key={k} className="flex justify-between gap-3">
                <dt className="text-text-muted">{k}</dt>
                <dd className="text-right text-text">{val}</dd>
              </div>
            ))}
          </dl>
        </SectionCard>

        <SectionCard title="Impact" description="From the latest replay of this version on the stored deals">
          {impact ? (
            <ul className="-my-3">
              <RunRow run={impact} />
            </ul>
          ) : (
            <p className="text-[13px] leading-[18px] text-text-muted">No impact replay has run for this version yet.</p>
          )}
        </SectionCard>

        <SectionCard title="Validation" description="Schema, quotes, tests, conflicts and replay">
          {v.validation.length === 0 ? (
            <p className="text-[13px] leading-[18px] text-text-muted">The validation chain has not run.</p>
          ) : (
            <ul className="-my-3 divide-y">
              {v.validation.map((r, i) => (
                <RunRow key={`${r.kind}-${i}`} run={r} />
              ))}
            </ul>
          )}
        </SectionCard>

        <SectionCard title="Conflicts" description="Other rules this version overlaps or contradicts">
          {v.conflicts && v.conflicts.length > 0 ? (
            <ul className="space-y-2">
              {v.conflicts.map((c, i) => (
                <li key={`${c.other_rule_key}-${i}`} className="text-[13px] leading-[18px]">
                  <span className="inline-flex items-center gap-1.5 font-medium text-text">
                    <GitCompareArrows className="size-3.5 text-text-muted" aria-hidden="true" />
                    {humanize(c.conflict_type)} · <MonoId value={c.other_rule_key} /> v{c.other_version_no}
                  </span>
                  {c.explanation && <p className="text-xs leading-4 text-text-muted">{c.explanation}</p>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[13px] leading-[18px] text-text-muted">No conflicts found.</p>
          )}
        </SectionCard>
      </div>
    </div>
  )
}

export function RuleVersionPage() {
  const { id = '' } = useParams()
  const version = useRuleVersion(id)
  const decide = useDecideVersion()
  const canReview = useCan('review_rule_versions')
  const [request, setRequest] = useState<CommentRequest | null>(null)
  const v = version.data

  function ask(decision: VersionDecision) {
    if (!v) return
    const label = `${v.rule_key} v${v.version_no}`
    const copy: Record<VersionDecision, Omit<CommentRequest, 'onConfirm'>> = {
      approve: {
        title: `Approve ${label}`,
        description: 'The version takes effect on its effective date (at once if that date has passed), once the law it cites is in force. You cannot approve a version you drafted or edited.',
        confirmLabel: 'Approve',
        required: false,
      },
      request_changes: { title: `Request changes · ${label}`, description: 'The version goes back to its author with your comment.', confirmLabel: 'Request changes', required: true },
      reject: { title: `Reject ${label}`, description: 'The version is closed and never takes effect.', confirmLabel: 'Reject', required: true },
    }
    setRequest({ ...copy[decision], onConfirm: (comment) => decide.mutate({ id: v.id, decision, comment }, { onSuccess: () => setRequest(null) }) })
  }

  const inReview = v?.status === 'in_review'
  // An AI draft that cannot pass validation never reaches review; a reviewer closes it here instead.
  const blockedAiDraft = v?.status === 'draft' && v.origin === 'ai_draft'
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: 'Compliance' }, { label: 'Regulatory inbox', to: '/inbox' }, { label: v ? `${v.rule_key} v${v.version_no}` : 'Rule version' }]}
        title={v ? `${v.rule_key} · v${v.version_no}` : 'Rule version'}
        documentTitle={v ? `${v.rule_key} v${v.version_no}` : 'Rule version'}
        subtitle={v ? `${humanize(v.status)} · ${humanize(v.origin)} · effective ${formatDate(v.effective_from)}` : undefined}
        actions={
          inReview ? (
            <div className="flex items-center gap-2">
              <Button variant="secondary" size="sm" disabled={decide.isPending || !canReview} onClick={() => ask('reject')}>
                Reject
              </Button>
              <Button variant="secondary" size="sm" disabled={decide.isPending || !canReview} onClick={() => ask('request_changes')}>
                Request changes
              </Button>
              <Button size="sm" disabled={decide.isPending || !canReview} onClick={() => ask('approve')}>
                Approve
              </Button>
            </div>
          ) : blockedAiDraft ? (
            <Button variant="secondary" size="sm" disabled={decide.isPending || !canReview} onClick={() => ask('reject')}>
              Reject draft
            </Button>
          ) : undefined
        }
      />
      {(inReview || blockedAiDraft) && !canReview && <NoPermissionNote action="review_rule_versions" className="mb-4" />}
      {version.isPending && (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]" role="status" aria-label="Loading the rule version">
          <SkeletonCard>
            <FieldsSkeleton fields={4} />
          </SkeletonCard>
          <SkeletonCard>
            <FieldsSkeleton fields={3} />
          </SkeletonCard>
        </div>
      )}
      {version.isError && (
        <div className="rounded-lg border bg-card">
          <ErrorState error={version.error} onRetry={() => void version.refetch()} />
        </div>
      )}
      {v && <VersionBody v={v} />}
      <CommentDialog request={request} pending={decide.isPending} onClose={() => setRequest(null)} />
    </>
  )
}
