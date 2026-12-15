import { Link } from 'react-router'
import { Bar, BarChart, CartesianGrid, LabelList, XAxis, YAxis } from 'recharts'

import { ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent, type ChartConfig } from '@/components/ui/chart'
import { formatCount, formatMoney, formatShortDate, rooftopShortName } from '@/lib/format'
import type { DashboardSummary } from '@/types'

/* Severity colours only appear in the severity chart. The other charts use the brand colour. */

const SEVERITY_CONFIG = {
  critical: { label: 'Critical', color: 'var(--dt-sev-critical)' },
  high: { label: 'High', color: 'var(--dt-sev-high)' },
  medium: { label: 'Medium', color: 'var(--dt-sev-medium)' },
  low: { label: 'Low', color: 'var(--dt-sev-low)' },
} satisfies ChartConfig

/** Legend order, most severe first. */
const LEGEND_ORDER = ['critical', 'high', 'medium', 'low']

/** Findings detected per day, stacked by severity. Axis for scale, no value labels. */
export function FindingsPerDayChart({ data }: { data: DashboardSummary['findings_by_day'] }) {
  const rows = data.map((d) => ({ ...d, label: formatShortDate(d.date) }))
  return (
    <ChartContainer config={SEVERITY_CONFIG} className="aspect-auto h-[304px] w-full" role="img" aria-label="Findings per day, stacked by severity">
      <BarChart data={rows} margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="label" tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={20} tickMargin={8} />
        <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={40} />
        <ChartTooltip cursor={{ fill: 'var(--muted)' }} content={<ChartTooltipContent />} />
        <ChartLegend content={<ChartLegendContent />} itemSorter={(item) => LEGEND_ORDER.indexOf(String(item.dataKey))} />
        <Bar dataKey="low" stackId="severity" fill="var(--color-low)" isAnimationActive={false} />
        <Bar dataKey="medium" stackId="severity" fill="var(--color-medium)" isAnimationActive={false} />
        <Bar dataKey="high" stackId="severity" fill="var(--color-high)" isAnimationActive={false} />
        <Bar dataKey="critical" stackId="severity" fill="var(--color-critical)" radius={[3, 3, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ChartContainer>
  )
}

/**
 * Open findings by type: one row per type, the label on its own line above a bar scaled to the largest count, the
 * count at the right. The labels are long sentences, so they get the full card width instead of a narrow axis column
 * (where they wrapped and overlapped). Each row opens the review queue filtered to that type.
 */
export function FindingsByTypeChart({ data }: { data: DashboardSummary['findings_by_type'] }) {
  const max = Math.max(1, ...data.map((d) => d.count))
  return (
    <ul className="space-y-1" aria-label="Open findings by type">
      {data.map((d) => (
        <li key={d.type}>
          <Link
            to={`/queue?type=${encodeURIComponent(d.type)}`}
            className="group block rounded-md px-1.5 py-1 hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
            title={`${d.label}: ${formatCount(d.count)} open. Open in the review queue`}
          >
            <span className="flex items-baseline justify-between gap-3 text-xs">
              <span className="truncate text-text-muted group-hover:text-foreground">{d.label}</span>
              <span className="shrink-0 tabular-nums text-foreground">{formatCount(d.count)}</span>
            </span>
            <span className="mt-1 block h-2 rounded-sm bg-muted" aria-hidden="true">
              <span className="block h-2 rounded-sm bg-[var(--dt-brand)]" style={{ width: `${(d.count / max) * 100}%` }} />
            </span>
          </Link>
        </li>
      ))}
    </ul>
  )
}

const EXPOSURE_CONFIG = { net_refund_exposure: { label: 'Net refund exposure', color: 'var(--dt-brand)' } } satisfies ChartConfig

/** Net refund exposure per rooftop (each deal's dollars counted once), with the amount at the end of each bar. */
export function ExposureByRooftopChart({ data }: { data: DashboardSummary['exposure_by_dealer'] }) {
  const rows = data.map((d) => ({ ...d, short: rooftopShortName(d.dealer_name) }))
  const height = Math.max(120, rows.length * 44 + 8)
  return (
    <ChartContainer config={EXPOSURE_CONFIG} className="aspect-auto w-full" style={{ height }} role="img" aria-label="Refund exposure by rooftop">
      <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 84, left: 0, bottom: 0 }} barCategoryGap={10}>
        <XAxis type="number" hide />
        <YAxis type="category" dataKey="short" width={84} tickLine={false} axisLine={false} />
        <Bar dataKey="net_refund_exposure" fill="var(--color-net_refund_exposure)" radius={3} isAnimationActive={false}>
          <LabelList dataKey="net_refund_exposure" position="right" formatter={(v: unknown) => formatMoney(Number(v))} className="fill-foreground text-xs tabular-nums" />
        </Bar>
      </BarChart>
    </ChartContainer>
  )
}
