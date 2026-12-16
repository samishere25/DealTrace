import { Inbox, Lock } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { NOT_ALLOWED, useCan } from '@/app/permissions'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { LoadingTable } from '@/components/common/LoadingTable'
import { MonoId } from '@/components/common/MonoId'
import { PageHeader } from '@/components/common/PageHeader'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { CommentDialog, type CommentRequest } from '@/features/inbox/components/CommentDialog'
import { RegWatchDemoButton, RegWatchDemoRun } from '@/features/inbox/components/RegWatchDemo'
import { LawSourcesButton } from '@/features/inbox/components/LawSourcesDialog'
import { useDecideItem, useInbox, useInboxDetails } from '@/features/inbox/hooks'
import { reasonText } from '@/features/inbox/reasons'
import { formatDate, formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { InboxItem } from '@/types/api.gen'

const ITEM_LABELS: Record<string, string> = {
  rule_version: 'Rule version',
  threshold_suggestion: 'Threshold suggestion',
  retirement_proposal: 'Retirement',
  watchlist_item: 'Watchlist',
  blocked_draft: 'Blocked AI draft',
  rejected_draft: 'Rejected AI draft',
}

// "open" is everything that still needs a person; rejected drafts are the record, on their own tab.
const TABS = ['open', 'rule_version', 'blocked_draft', 'threshold_suggestion', 'retirement_proposal', 'watchlist_item', 'rejected_draft'] as const
type Tab = (typeof TABS)[number]
const isOpen = (i: InboxItem) => i.item_type !== 'rejected_draft'

function humanize(code: string): string {
  const t = code.replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

/**
 * Regulatory inbox: rule versions drafted from new law (or edited by hand) waiting for review, threshold suggestions,
 * retirement proposals when a law ends, new watchlist items, and AI drafts the validation chain rejected. Nothing
 * takes effect until a person decides.
 */
export function InboxPage() {
  const [params, setParams] = useSearchParams()
  const tab = (TABS as readonly string[]).includes(params.get('type') ?? '') ? (params.get('type') as Tab) : 'open'
  // Reading and deciding the inbox are reviewer actions; other roles see who can, instead of a refused request.
  const canReview = useCan('review_rule_versions')
  const inbox = useInbox(canReview)
  const details = useInboxDetails(canReview)
  const decide = useDecideItem()
  const [request, setRequest] = useState<CommentRequest | null>(null)

  const items = inbox.data ?? []
  const shown = tab === 'open' ? items.filter(isOpen) : items.filter((i) => i.item_type === tab)
  const count = (t: Tab) => (t === 'open' ? items.filter(isOpen).length : items.filter((i) => i.item_type === t).length)
  // Only tabs that hold something, plus "Needs decision" and the rejected record.
  const tabs = TABS.filter((t) => t === 'open' || t === 'rejected_draft' || !inbox.data || count(t) > 0)

  function detail(i: InboxItem): string {
    if (i.item_type === 'threshold_suggestion') {
      const s = details.suggestions.data?.find((x) => x.id === i.item_id)
      return s ? `${s.parameter}: ${s.current_value} → ${s.suggested_value}${s.rationale ? ` · ${s.rationale}` : ''}` : ''
    }
    if (i.item_type === 'retirement_proposal') {
      const r = details.retirements.data?.find((x) => x.id === i.item_id)
      return r ? `The law is ${r.trigger_status}; the rule would stop applying from ${formatDate(r.proposed_effective_to)}.` : ''
    }
    if (i.item_type === 'watchlist_item') {
      const w = details.watchlist.data?.find((x) => x.id === i.item_id)
      return w ? `${w.citation ?? w.instrument_type} · ${w.reason}` : ''
    }
    // Codes from the validation chain read as sentences; a rejected draft's own sentence came from a reviewer.
    const reason = i.reason ?? ''
    return reason.startsWith('auto:') || i.item_type === 'rejected_draft' ? reasonText(reason) : reason
  }

  function onDone() {
    setRequest(null)
  }

  function actions(i: InboxItem) {
    const busy = decide.isPending
    switch (i.item_type) {
      case 'rule_version':
      case 'blocked_draft':
        return (
          <Button asChild size="sm">
            <Link to={`/inbox/versions/${i.item_id}`}>Review</Link>
          </Button>
        )
      case 'rejected_draft':
        return (
          <Button asChild variant="secondary" size="sm">
            <Link to={`/inbox/versions/${i.item_id}`}>Open</Link>
          </Button>
        )
      case 'threshold_suggestion':
      case 'retirement_proposal': {
        const kind = i.item_type
        const ask = (accept: boolean) =>
          setRequest({
            title: `${accept ? 'Accept' : 'Reject'} ${kind === 'threshold_suggestion' ? 'suggestion' : 'retirement'} · ${i.rule_key ?? ''}`,
            description:
              kind === 'threshold_suggestion'
                ? accept
                  ? 'A new draft version with the suggested value is created; it goes through review like any other version.'
                  : 'The rule keeps its current value.'
                : accept
                  ? 'The rule version stops applying from the law’s end date.'
                  : 'The rule version keeps applying.',
            confirmLabel: accept ? 'Accept' : 'Reject',
            required: kind === 'retirement_proposal',
            onConfirm: (comment) => decide.mutate({ kind, id: i.item_id, accept, comment }, { onSuccess: onDone }),
          })
        return (
          <span className="flex justify-end gap-1.5">
            <Button size="sm" disabled={busy} onClick={() => ask(true)}>
              Accept
            </Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={() => ask(false)}>
              Reject
            </Button>
          </span>
        )
      }
      case 'watchlist_item':
        return (
          <span className="flex justify-end gap-1.5">
            <Button size="sm" disabled={busy} onClick={() => decide.mutate({ kind: 'watchlist_item', id: i.item_id, status: 'promoted' })}>
              Promote
            </Button>
            <Button size="sm" variant="secondary" disabled={busy} onClick={() => decide.mutate({ kind: 'watchlist_item', id: i.item_id, status: 'acknowledged' })}>
              Acknowledge
            </Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => decide.mutate({ kind: 'watchlist_item', id: i.item_id, status: 'dismissed' })}>
              Dismiss
            </Button>
          </span>
        )
      default:
        return null
    }
  }

  const header = (
    <PageHeader
      breadcrumbs={[{ label: 'Compliance' }, { label: 'Regulatory inbox' }]}
      title="Regulatory inbox"
      subtitle="Rule changes drafted from new law, suggestions and retirements. Nothing takes effect until a reviewer decides."
      actions={
        canReview ? (
          <div className="flex items-start gap-2">
            <LawSourcesButton />
            <RegWatchDemoButton />
          </div>
        ) : undefined
      }
    />
  )

  if (!canReview) {
    return (
      <>
        {header}
        <div className="rounded-lg border bg-card">
          <EmptyState icon={Lock} title={NOT_ALLOWED.review_rule_versions} action={{ label: 'Open rules', to: '/rules' }} />
        </div>
      </>
    )
  }

  return (
    <>
      {header}
      <RegWatchDemoRun />
      <div className="flex flex-col gap-4">
        <Tabs
          value={tab}
          onValueChange={(v) =>
            setParams((prev) => {
              const next = new URLSearchParams(prev)
              if (v === 'open') next.delete('type')
              else next.set('type', v)
              return next
            })
          }
        >
          <TabsList className="h-9 gap-0.5 rounded-lg border bg-surface p-[3px] group-data-[orientation=horizontal]/tabs:h-9">
            {tabs.map((t) => (
              <TabsTrigger
                key={t}
                value={t}
                className="h-full flex-none px-3 text-[13px] text-text-muted data-[state=active]:border-brand/15 data-[state=active]:bg-brand-subtle data-[state=active]:text-brand data-[state=active]:shadow-none"
              >
                {t === 'open' ? 'Needs decision' : ITEM_LABELS[t]}
                <span className="rounded-md border px-1.5 text-xs leading-4 font-medium tabular-nums">{inbox.data ? count(t) : '–'}</span>
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>

        {inbox.isPending && <LoadingTable rows={6} columns={[{ width: 'w-28' }, { width: 'w-64' }, { width: 'w-20' }, { width: 'w-32' }, { width: 'w-40', align: 'right' }]} />}
        {inbox.isError && (
          <div className="rounded-lg border bg-card">
            <ErrorState error={inbox.error} onRetry={() => void inbox.refetch()} />
          </div>
        )}
        {inbox.data && shown.length === 0 && (
          <div className="rounded-lg border bg-card">
            <EmptyState
              icon={Inbox}
              title={tab === 'open' ? 'Nothing is waiting for a decision.' : `No ${ITEM_LABELS[tab]?.toLowerCase()} items.`}
              description={
                tab === 'open'
                  ? count('rejected_draft') > 0
                    ? `New law, suggestions and retirements appear here as they arrive. ${count('rejected_draft')} AI drafts were rejected by the validation chain or a reviewer; they stay on record.`
                    : 'New law, suggestions and retirements appear here as they arrive.'
                  : undefined
              }
              action={
                tab === 'open'
                  ? count('rejected_draft') > 0
                    ? { label: 'Show rejected drafts', onClick: () => setParams(new URLSearchParams({ type: 'rejected_draft' })) }
                    : undefined
                  : { label: 'Back to needs decision', onClick: () => setParams(new URLSearchParams()) }
              }
            />
          </div>
        )}
        {shown.length > 0 && (
          <div className="overflow-hidden rounded-lg border bg-card">
            <Table aria-label="Regulatory inbox">
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Type</TableHead>
                  <TableHead className="px-2">Item</TableHead>
                  <TableHead className="px-2">Status</TableHead>
                  <TableHead className="px-2">Received</TableHead>
                  <TableHead className="px-4 text-right">Decision</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((i) => (
                  <TableRow key={`${i.item_type}-${i.item_id}`}>
                    <TableCell className="px-4 align-top">
                      <span className={cn('rounded-md border px-1.5 text-xs leading-5 whitespace-nowrap', i.item_type === 'rejected_draft' ? 'border-sev-high/30 text-sev-high' : 'text-text-muted')}>
                        {ITEM_LABELS[i.item_type] ?? humanize(i.item_type)}
                      </span>
                    </TableCell>
                    <TableCell className="max-w-[520px] px-2 align-top">
                      <p className="text-[13px] leading-[18px] font-medium text-text">{i.title}</p>
                      {i.rule_key && <MonoId value={i.rule_key} />}
                      {detail(i) && <p className="mt-0.5 text-xs leading-4 whitespace-normal text-text-muted">{detail(i)}</p>}
                    </TableCell>
                    <TableCell className="px-2 align-top text-text-muted">{humanize(i.status)}</TableCell>
                    <TableCell className="px-2 align-top whitespace-nowrap text-text-muted">{formatDateTime(i.created_at)}</TableCell>
                    <TableCell className="px-4 text-right align-top">{actions(i)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>
      <CommentDialog request={request} pending={decide.isPending} onClose={() => setRequest(null)} />
    </>
  )
}
