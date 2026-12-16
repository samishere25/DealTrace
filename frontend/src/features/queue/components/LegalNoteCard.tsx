import { Loader2, Scale } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { SectionCard } from '@/components/common/SectionCard'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useAddLegalNote } from '@/features/queue/hooks'
import type { FindingDetail } from '@/types'

const MAX = 1000

/** A legal reviewer's note on a finding escalated to legal. It never changes the status: the compliance officer decides. */
export function LegalNoteCard({ detail }: { detail: FindingDetail }) {
  const { finding } = detail
  const [note, setNote] = useState('')
  const add = useAddLegalNote()
  const escalated = finding.status === 'Escalated'

  function submit() {
    add.mutate(
      { findingId: finding.id, note },
      {
        onSuccess: () => {
          setNote('')
          toast.success(`Legal note added to ${finding.id}. The person who escalated it was notified.`)
        },
        onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not add the legal note'),
      },
    )
  }

  return (
    <SectionCard title="Legal review" description="Your note goes in the decision history and the audit log. The compliance officer decides.">
      {escalated ? (
        <div className="flex flex-col gap-2">
          <Label htmlFor={`legal-note-${finding.id}`}>Legal note</Label>
          <Textarea
            id={`legal-note-${finding.id}`}
            value={note}
            maxLength={MAX}
            rows={4}
            placeholder="Your legal view on this finding, for example which remedy applies."
            onChange={(e) => setNote(e.target.value)}
          />
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs leading-4 text-text-muted tabular-nums">
              {note.length}/{MAX}
            </span>
            <Button size="sm" onClick={submit} disabled={add.isPending || note.trim().length === 0}>
              {add.isPending ? <Loader2 className="animate-spin" /> : <Scale />}
              Add legal note
            </Button>
          </div>
        </div>
      ) : (
        <p className="text-[13px] leading-[18px] text-text-muted">A legal note can be added once a compliance officer escalates this finding.</p>
      )}
    </SectionCard>
  )
}
