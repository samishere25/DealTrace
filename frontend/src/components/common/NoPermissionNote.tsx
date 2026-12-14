import { Lock } from 'lucide-react'

import { NOT_ALLOWED, type Action } from '@/app/permissions'
import { cn } from '@/lib/utils'

/** One muted line under controls the signed-in role cannot use, saying who can. */
export function NoPermissionNote({ action, className }: { action: Action; className?: string }) {
  return (
    <p role="note" className={cn('flex items-start gap-1.5 text-xs leading-4 text-text-muted', className)}>
      <Lock className="mt-px size-3 shrink-0" aria-hidden="true" />
      {NOT_ALLOWED[action]}
    </p>
  )
}
