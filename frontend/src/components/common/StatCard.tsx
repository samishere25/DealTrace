import { ArrowDownRight, ArrowUpRight, Minus, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

export type ChangeTone = 'positive' | 'negative' | 'neutral'

export interface StatChange {
  /** For example "+12% vs last 30 days". */
  text: string
  direction: 'up' | 'down' | 'flat'
  /** Whether the change is good news. A rise in open findings is negative. */
  tone: ChangeTone
}

interface StatCardProps {
  label: string
  value?: ReactNode
  /** Small muted line under the value, for example an upper bound. */
  note?: ReactNode
  change?: StatChange
  loading?: boolean
  /** Small icon chip in the top-right corner. */
  icon?: LucideIcon
  /** Accent the icon chip for figures that need attention. */
  tone?: 'default' | 'attention'
  className?: string
}

const TONE: Record<ChangeTone, string> = {
  positive: 'text-success',
  negative: 'text-sev-high',
  neutral: 'text-text-muted',
}

/** Small muted label, 24px semibold value, small change indicator. */
export function StatCard({ label, value, note, change, loading = false, icon: Icon, tone = 'default', className }: StatCardProps) {
  if (loading) return <StatCardSkeleton className={className} />
  const Arrow = change?.direction === 'up' ? ArrowUpRight : change?.direction === 'down' ? ArrowDownRight : Minus
  return (
    <div className={cn('rounded-lg border bg-card p-4', className)}>
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs leading-4 font-medium text-text-muted">{label}</p>
        {Icon && (
          <span
            className={cn(
              'grid size-7 shrink-0 place-items-center rounded-md border',
              tone === 'attention' ? 'border-sev-high/15 bg-sev-high/10 text-sev-high' : 'bg-app text-text-muted',
            )}
            aria-hidden="true"
          >
            <Icon className="size-4" />
          </span>
        )}
      </div>
      <p className={cn(Icon ? '-mt-1' : 'mt-1', 'text-2xl leading-8 font-semibold tracking-tight text-text tabular-nums')}>{value}</p>
      {note && <p className="text-xs leading-4 text-text-muted tabular-nums">{note}</p>}
      {change && (
        <p className={cn('mt-2 flex items-center gap-1 border-t pt-2 text-xs leading-4 tabular-nums', TONE[change.tone])}>
          <Arrow className="size-3.5" strokeWidth={1.75} aria-hidden="true" />
          {change.text}
        </p>
      )}
    </div>
  )
}

export function StatCardSkeleton({ className }: { className?: string }) {
  return (
    <div className={cn('rounded-lg border bg-card p-4', className)} aria-hidden="true">
      <Skeleton className="h-3 w-24" />
      <Skeleton className="mt-3 h-6 w-32" />
      <Skeleton className="mt-3 h-3 w-36" />
    </div>
  )
}
