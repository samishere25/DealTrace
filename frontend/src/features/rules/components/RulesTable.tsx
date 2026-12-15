import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Switch } from '@/components/ui/switch'
import { StatusBadge } from '@/components/common/StatusBadge'
import { formatDate } from '@/lib/format'
import { STAGE_LABEL } from '@/lib/ruleStage'
import { cn } from '@/lib/utils'
import type { Rule } from '@/types'

interface RulesTableProps {
  rules: Rule[]
  onOpen: (id: string) => void
  onToggle: (id: string, enabled: boolean) => void
  /** False for a role that cannot turn rules on or off: the switches show the state but do not move. */
  canToggle?: boolean
  /** Dim the rows while a new filter loads. */
  stale: boolean
}

/** Rules in force are Active. Anything else (approved for later, in review, rejected) is greyed out and cannot be switched on. */
export function RulesTable({ rules, onOpen, onToggle, stale, canToggle = true }: RulesTableProps) {
  return (
    <div className="overflow-x-auto rounded-lg border bg-card">
      <Table aria-label="Rules" className={cn(stale && 'opacity-60 transition-opacity')}>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead className="px-4">Rule ID</TableHead>
            <TableHead className="px-2">Name</TableHead>
            <TableHead className="px-2">Jurisdiction</TableHead>
            <TableHead className="hidden px-2 2xl:table-cell">Source</TableHead>
            <TableHead className="px-2">Effective from</TableHead>
            <TableHead className="px-2">Version</TableHead>
            <TableHead className="px-2">Status</TableHead>
            <TableHead className="px-4 text-right">Enabled</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rules.map((r) => {
            const draft = r.status === 'Draft'
            return (
              <TableRow key={r.id} className={cn('cursor-pointer', draft && 'bg-app/60 text-text-muted')} onClick={() => onOpen(r.id)}>
                <TableCell className="px-4">
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation()
                      onOpen(r.id)
                    }}
                    className={cn('rounded-sm font-mono text-xs outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand', draft ? 'text-text-muted' : 'text-brand')}
                  >
                    {r.id}
                  </button>
                </TableCell>
                <TableCell className="px-2">
                  <span className="block max-w-[240px] truncate" title={r.name}>
                    {r.name}
                  </span>
                </TableCell>
                <TableCell className="px-2">
                  <span className="block max-w-[170px] truncate" title={r.jurisdiction}>
                    {r.jurisdiction}
                  </span>
                </TableCell>
                <TableCell className="hidden px-2 2xl:table-cell">
                  <span className="block max-w-[210px] truncate" title={r.source}>
                    {r.source}
                  </span>
                </TableCell>
                <TableCell className="px-2 tabular-nums">{formatDate(r.effective_from)}</TableCell>
                <TableCell className="px-2 font-mono text-xs">{r.version}</TableCell>
                <TableCell className="px-2">
                  <StatusBadge
                    status={STAGE_LABEL[r.stage]}
                    className={cn('whitespace-nowrap', draft && 'text-text-muted', r.stage === 'rejected' && 'border-dashed', r.stage === 'scheduled' && 'border-brand/30 text-brand')}
                  />
                </TableCell>
                <TableCell className="px-4 text-right" onClick={(e) => e.stopPropagation()}>
                  <Switch
                    checked={r.enabled && !draft}
                    disabled={draft || !canToggle}
                    onCheckedChange={(on) => onToggle(r.id, on)}
                    aria-label={draft ? `${r.id} is not in force and cannot be enabled` : `${r.enabled ? 'Disable' : 'Enable'} ${r.id}`}
                  />
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </div>
  )
}
