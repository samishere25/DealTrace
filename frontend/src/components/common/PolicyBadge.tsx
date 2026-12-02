import { BookOpenCheck } from 'lucide-react'

import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import type { FindingLane } from '@/types'

/**
 * Marks a finding checked against the internal best-practice policy, which is not law. Law-lane (CARS Act)
 * findings get no badge: their label already reads "Potential violation – human review required".
 */
export function PolicyBadge({ lane, className }: { lane: FindingLane; className?: string }) {
  if (lane !== 'policy') return null
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          className={cn(
            'inline-flex h-5 items-center gap-1 rounded-md border bg-card px-1.5 text-xs leading-4 font-medium whitespace-nowrap text-text-muted outline-none focus-visible:ring-2 focus-visible:ring-brand',
            className,
          )}
        >
          <BookOpenCheck className="size-3" aria-hidden="true" />
          Policy
        </span>
      </TooltipTrigger>
      <TooltipContent>Internal best-practice policy, not law. Policy check – review recommended.</TooltipContent>
    </Tooltip>
  )
}
