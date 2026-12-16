import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Landmark, LoaderCircle } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { useCan } from '@/app/permissions'
import { ErrorState } from '@/components/common/ErrorState'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { INBOX_KEY } from '@/features/inbox/hooks'
import { api } from '@/lib/api'
import { formatDate, pacificDate } from '@/lib/format'
import { cn } from '@/lib/utils'
import type * as G from '@/types/api.gen'

const KEY = ['regwatch', 'documents'] as const
const ENDED = new Set(['repealed', 'vacated', 'withdrawn', 'failed'])
/** The status offered first: the common ways a law stops applying. */
const PREFERRED = ['withdrawn', 'repealed']

function humanize(s: string): string {
  return s.replace(/_/g, ' ')
}

function StatusChip({ status, inForce }: { status: string; inForce: boolean }) {
  return (
    <span
      className={cn(
        'rounded-md border px-1.5 text-xs leading-5 whitespace-nowrap capitalize',
        inForce ? 'border-success/30 text-success' : ENDED.has(status) ? 'border-sev-high/30 text-sev-high' : 'text-text-muted',
      )}
    >
      {humanize(status)}
    </span>
  )
}

/** The form a legal reviewer fills to record a law's new status. */
function ChangeStatusForm({ doc, onDone }: { doc: G.DocumentOut; onDone: () => void }) {
  const queryClient = useQueryClient()
  const next = doc.next_statuses ?? []
  const [toStatus, setToStatus] = useState(PREFERRED.find((s) => next.includes(s)) ?? next[0] ?? '')
  const [effectiveOn, setEffectiveOn] = useState(pacificDate(new Date().toISOString()))
  const [note, setNote] = useState('')
  const change = useMutation({
    mutationFn: () => api.changeLegalStatus(doc.id, toStatus, effectiveOn, note),
    onSuccess: (d) => {
      toast.success(
        ENDED.has(d.legal_status)
          ? `${d.citation ?? d.title} is now ${humanize(d.legal_status)}. Rules citing it get a retirement proposal in this inbox; none is retired by itself.`
          : `${d.citation ?? d.title} is now ${humanize(d.legal_status)}. LEGAL_STATUS_CHANGED is in the audit chain.`,
      )
      void queryClient.invalidateQueries({ queryKey: KEY })
      void queryClient.invalidateQueries({ queryKey: INBOX_KEY })
      onDone()
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not change the status'),
  })
  const id = `law-${doc.id}`

  return (
    <div className="mt-2 flex flex-col gap-3 rounded-md border bg-app p-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-status`}>New status</Label>
          <Select value={toStatus} onValueChange={setToStatus}>
            <SelectTrigger id={`${id}-status`} size="sm" className="w-full capitalize">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {next.map((s) => (
                <SelectItem key={s} value={s} className="capitalize">
                  {humanize(s)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${id}-date`}>Legal date</Label>
          <Input id={`${id}-date`} type="date" value={effectiveOn} onChange={(e) => setEffectiveOn(e.target.value)} className="h-8" />
        </div>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-note`}>Why (kept in the audit log)</Label>
        <Textarea
          id={`${id}-note`}
          rows={2}
          maxLength={1000}
          value={note}
          placeholder="For example: withdrawn by the agency's final action published on this date."
          onChange={(e) => setNote(e.target.value)}
        />
      </div>
      <p className="text-xs leading-4 text-text-muted">
        The latest stored copy of this law is kept as the evidence. If the law ends, every rule citing it gets a retirement proposal here
        for a person to decide; no rule is switched off by itself.
      </p>
      <div className="flex justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={onDone} disabled={change.isPending}>
          Cancel
        </Button>
        <Button size="sm" onClick={() => change.mutate()} disabled={change.isPending || !toStatus || !effectiveOn || note.trim().length < 3}>
          {change.isPending && <LoaderCircle className="animate-spin" />}
          Record status
        </Button>
      </div>
    </div>
  )
}

/** Every tracked law with its legal status. A legal reviewer can record a new status (withdrawn, repealed, stayed, ...). */
export function LawSourcesButton() {
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const canChange = useCan('change_legal_status')
  const docs = useQuery({ queryKey: KEY, queryFn: api.listLegalDocuments, enabled: open })

  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        <Landmark />
        Law sources
      </Button>
      <Dialog
        open={open}
        onOpenChange={(o) => {
          setOpen(o)
          if (!o) setEditing(null)
        }}
      >
        <DialogContent className="max-h-[90vh] overflow-x-hidden overflow-y-auto sm:max-w-3xl [&>*]:min-w-0">
          <DialogHeader>
            <DialogTitle>Law sources</DialogTitle>
            <DialogDescription>
              The laws DealTrace tracks and their legal status today. A legal reviewer records a change, such as a law being withdrawn or
              repealed, with its legal date.
            </DialogDescription>
          </DialogHeader>
          {!canChange && <NoPermissionNote action="change_legal_status" />}
          {docs.isPending && (
            <div className="flex flex-col gap-2">
              {Array.from({ length: 6 }, (_, i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          )}
          {docs.isError && <ErrorState error={docs.error} onRetry={() => void docs.refetch()} />}
          {docs.data && (
            <ul className="divide-y rounded-md border">
              {docs.data.map((d) => (
                <li key={d.id} className="px-3 py-2.5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-[13px] leading-[18px] font-medium text-text">{d.citation ?? d.external_id}</p>
                      <p className="truncate text-xs leading-4 text-text-muted">
                        {d.title} · {humanize(d.instrument_type)}
                        {d.operative_on ? ` · in force from ${formatDate(d.operative_on)}` : ''}
                        {d.ended_on ? ` · ended ${formatDate(d.ended_on)}` : ''}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <StatusChip status={d.legal_status} inForce={d.in_force} />
                      {canChange && (d.next_statuses?.length ?? 0) > 0 && editing !== d.id && (
                        <Button size="sm" variant="secondary" onClick={() => setEditing(d.id)}>
                          Change status
                        </Button>
                      )}
                    </div>
                  </div>
                  {editing === d.id && <ChangeStatusForm doc={d} onDone={() => setEditing(null)} />}
                </li>
              ))}
            </ul>
          )}
          <DialogFooter>
            <Button variant="secondary" onClick={() => setOpen(false)}>
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
