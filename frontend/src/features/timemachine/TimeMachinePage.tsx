import { useEffect, useMemo, useState } from 'react'
import { History, Lock, ShieldAlert, TrendingDown, TrendingUp } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { Money } from '@/components/common/Money'
import { PageHeader } from '@/components/common/PageHeader'
import { PolicyBadge } from '@/components/common/PolicyBadge'
import { SectionCard } from '@/components/common/SectionCard'
import { SeverityBadge } from '@/components/common/SeverityBadge'
import { StatCard } from '@/components/common/StatCard'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Slider } from '@/components/ui/slider'
import { Switch } from '@/components/ui/switch'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useRulebookReplay, useRulebookTimeline } from '@/features/timemachine/hooks'
import type { Movement, TimeMachineResult } from '@/types'

const DAY = 86_400_000
/** How long the slider rests before a replay runs, so dragging does not fire one request per day. */
const SETTLE_MS = 350
const SAMPLE = 400

function toDay(iso: string): number {
  return Math.floor(new Date(`${iso}T00:00:00Z`).getTime() / DAY)
}

function toISO(day: number): string {
  return new Date(day * DAY).toISOString().slice(0, 10)
}

function longDate(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

const MOVEMENT: Record<Movement, { label: string; classes: string }> = {
  newly_failing: { label: 'Newly failing', classes: 'bg-sev-critical/10 text-sev-critical' },
  unchanged_failing: { label: 'Already failing', classes: 'bg-sev-medium/10 text-sev-medium' },
  no_longer_failing: { label: 'No longer failing', classes: 'bg-sev-low/10 text-sev-low' },
  unchanged_clear: { label: 'Clear', classes: 'text-text-muted' },
}

function MovementBadge({ movement }: { movement: Movement }) {
  const { label, classes } = MOVEMENT[movement]
  return <span className={`inline-flex h-5 items-center rounded-md px-2 text-xs leading-4 font-medium whitespace-nowrap ${classes}`}>{label}</span>
}

/** The stops drawn under the slider: the dates on which the rulebook itself changes. */
function StopMarks({ stops, min, max }: { stops: { on: string; label: string; kind: string }[]; min: number; max: number }) {
  const span = Math.max(max - min, 1)
  return (
    <div className="relative h-7">
      {stops.map((s) => {
        const left = ((toDay(s.on) - min) / span) * 100
        if (left < 0 || left > 100) return null
        return (
          <span
            key={`${s.on}-${s.kind}`}
            className="absolute top-0 -translate-x-1/2 text-[11px] leading-4 whitespace-nowrap text-text-muted"
            style={{ left: `${left}%` }}
            title={s.label}
          >
            <span className="mx-auto mb-0.5 block h-2 w-px bg-border" aria-hidden="true" />
            {s.on.slice(5)}
          </span>
        )
      })}
    </div>
  )
}

function Results({ result }: { result: TimeMachineResult }) {
  const worse = result.exposure_delta > 0
  return (
    <>
      <div className="grid gap-4 md:grid-cols-4">
        <StatCard
          label="Deals that would fail"
          value={`${result.as_of_failing_deals} of ${result.scanned_deals}`}
          icon={ShieldAlert}
          tone={result.newly_failing_deals > 0 ? 'attention' : 'default'}
        />
        <StatCard label="Newly failing" value={result.newly_failing_deals} icon={TrendingUp} tone={result.newly_failing_deals > 0 ? 'attention' : 'default'} />
        <StatCard label="No longer failing" value={result.no_longer_failing_deals} icon={TrendingDown} />
        <StatCard label="Refund exposure" value={<Money value={result.as_of_exposure} />} icon={History} tone={worse ? 'attention' : 'default'} />
      </div>

      <SectionCard
        title="Against the rules each deal was judged by"
        description={`On their own dates these deals open ${result.baseline_failing_deals} failing deals and ${new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(result.baseline_exposure)} of exposure. Moving the rulebook to ${longDate(result.as_of)} changes exposure by`}
      >
        <p className="text-2xl font-semibold tabular-nums">
          <Money value={result.exposure_delta} signed />
        </p>
        <p className="mt-1 text-[13px] leading-[18px] text-text-muted">
          {result.rulebook.length} rule{result.rulebook.length === 1 ? '' : 's'} in force on that date · {result.scanned_deals} of {result.total_deals} deals
          scanned in {result.elapsed_ms} ms
          {result.truncated && ' · raise the sample to scan more'}
        </p>
      </SectionCard>

      {result.by_rule.length > 0 && (
        <SectionCard title="By rule" description="How many of the scanned deals each rule fires on, against how many it fires on today." flush>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Rule</TableHead>
                <TableHead>Severity</TableHead>
                <TableHead className="text-right">On this date</TableHead>
                <TableHead className="text-right">On the deal's date</TableHead>
                <TableHead className="text-right">Change</TableHead>
                <TableHead className="text-right">Exposure</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {result.by_rule.map((r) => (
                <TableRow key={r.rule_key}>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <Link to={`/rules/${r.rule_key}/blast-radius`} className="font-mono text-xs hover:underline">
                        {r.rule_key}
                      </Link>
                      <PolicyBadge lane={r.lane} />
                      {!r.in_force && (
                        <Badge variant="outline" className="h-5 border-dashed bg-card font-medium text-text-muted">
                          Not in force
                        </Badge>
                      )}
                    </div>
                    <p className="mt-0.5 text-[13px] leading-[18px] text-text-muted">{r.title}</p>
                  </TableCell>
                  <TableCell>
                    <SeverityBadge severity={r.severity} />
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{r.as_of_fires}</TableCell>
                  <TableCell className="text-right tabular-nums text-text-muted">{r.baseline_fires}</TableCell>
                  <TableCell className={`text-right tabular-nums ${r.delta > 0 ? 'text-sev-critical' : r.delta < 0 ? 'text-sev-low' : 'text-text-muted'}`}>
                    {r.delta > 0 ? `+${r.delta}` : r.delta}
                  </TableCell>
                  <TableCell className="text-right">
                    <Money value={r.as_of_exposure} mono />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </SectionCard>
      )}

      {result.deals.length > 0 && (
        <SectionCard title="Deals" description="Newly failing first. Nothing here has been written to any deal." flush>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Deal</TableHead>
                <TableHead>Rooftop</TableHead>
                <TableHead>Contracted</TableHead>
                <TableHead>Change</TableHead>
                <TableHead>Rules</TableHead>
                <TableHead className="text-right">Exposure</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {result.deals.map((d) => (
                <TableRow key={d.deal_id}>
                  <TableCell>
                    <Link to={`/deals/${d.deal_number}`} className="font-mono text-xs hover:underline">
                      {d.deal_number}
                    </Link>
                  </TableCell>
                  <TableCell className="text-[13px] leading-[18px]">{d.dealer_name}</TableCell>
                  <TableCell className="text-[13px] leading-[18px] text-text-muted">{d.contracted_on ?? '—'}</TableCell>
                  <TableCell>
                    <MovementBadge movement={d.movement} />
                  </TableCell>
                  <TableCell className="font-mono text-[11px] leading-4 text-text-muted">{d.rule_keys.join(', ')}</TableCell>
                  <TableCell className="text-right">
                    <Money value={d.exposure} mono />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </SectionCard>
      )}
    </>
  )
}

export function TimeMachinePage() {
  const timeline = useRulebookTimeline()
  const replay = useRulebookReplay()
  const [picked, setPicked] = useState<number | null>(null)
  const [includePending, setIncludePending] = useState(true)
  const { mutate } = replay

  const range = useMemo(() => {
    if (!timeline.data) return null
    // A year past the last change, so "what if this lands next year" is reachable.
    const min = toDay(timeline.data.min_date)
    const max = Math.max(toDay(timeline.data.max_date), toDay(timeline.data.today)) + 365
    return { min, max }
  }, [timeline.data])

  // Today until the reviewer moves the slider, so there is no state to synchronise.
  const today = timeline.data ? toDay(timeline.data.today) : null
  const day = picked ?? today

  // The replay follows the slider once it settles, so a drag costs one request, not one per day.
  useEffect(() => {
    if (day === null) return
    const id = setTimeout(() => {
      mutate({ as_of: toISO(day), include_pending: includePending, scope: { limit: SAMPLE } })
    }, SETTLE_MS)
    return () => clearTimeout(id)
  }, [day, includePending, mutate])

  const asOf = day === null ? null : toISO(day)
  const crumbs = [{ label: 'Tools' }, { label: 'Law time machine' }]

  return (
    <>
      <PageHeader
        breadcrumbs={crumbs}
        title="Law time machine"
        subtitle="Move the rulebook to any date and replay your stored deals against it."
        icon={History}
        actions={
          <span className="inline-flex h-7 items-center gap-1.5 rounded-md border bg-card px-2 text-xs leading-4 font-medium text-text-muted">
            <Lock className="size-3" aria-hidden="true" />
            Simulation · nothing is saved
          </span>
        }
      />

      <div className="flex flex-col gap-4">
        <SectionCard
          title={asOf ? longDate(asOf) : 'Choose a date'}
          description="Every deal below is judged by the rules in force on this date, instead of the rules in force on its own date."
          action={
            <label className="flex items-center gap-2 text-[13px] leading-[18px] text-text-muted">
              <Switch checked={includePending} onCheckedChange={setIncludePending} aria-label="Count approved and scheduled rules" />
              Count scheduled rules
            </label>
          }
        >
          {timeline.isError ? (
            <ErrorState error={timeline.error} onRetry={() => timeline.refetch()} />
          ) : !range || day === null ? (
            <Skeleton className="h-10 w-full" />
          ) : (
            <>
              <Slider
                min={range.min}
                max={range.max}
                step={1}
                value={[day]}
                onValueChange={([next]) => setPicked(next)}
                aria-label="The date the rulebook is taken from"
              />
              <StopMarks stops={timeline.data?.stops ?? []} min={range.min} max={range.max} />
              <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] leading-[18px] text-text-muted">
                <span>{toISO(range.min)}</span>
                <div className="flex gap-2">
                  {timeline.data && (
                    <Button variant="outline" size="sm" onClick={() => setPicked(toDay(timeline.data.today))}>
                      Today
                    </Button>
                  )}
                  {timeline.data?.stops.slice(0, 3).map((s) => (
                    <Button key={`${s.on}-${s.kind}`} variant="outline" size="sm" onClick={() => setPicked(toDay(s.on))} title={s.label}>
                      {s.on}
                    </Button>
                  ))}
                </div>
                <span>{toISO(range.max)}</span>
              </div>
            </>
          )}
        </SectionCard>

        {replay.isError && (
          <div className="rounded-lg border bg-card">
            <ErrorState error={replay.error} onRetry={() => replay.variables && replay.mutate(replay.variables)} />
          </div>
        )}
        {replay.data && replay.data.rulebook.length === 0 && (
          <div className="rounded-lg border bg-card">
            <EmptyState
              icon={ShieldAlert}
              title={`No rule was in force on ${asOf ? longDate(asOf) : 'this date'}. Approve rule cards in the regulatory inbox, or move the slider to a later date.`}
              action={{ label: 'Regulatory inbox', to: '/inbox' }}
            />
          </div>
        )}
        {replay.data && replay.data.rulebook.length > 0 && <Results result={replay.data} />}
        {!replay.data && !replay.isError && (
          <div className="grid gap-4 md:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-24" />
            ))}
          </div>
        )}
      </div>
    </>
  )
}
