import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Download, FileArchive, LoaderCircle, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

import { ErrorState } from '@/components/common/ErrorState'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { formatBytes, saveEvidencePack } from '@/features/evidence/download'
import { api } from '@/lib/api'
import { formatDate, formatDateTime, shortHash } from '@/lib/format'

interface Props {
  dealId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

/** Builds the pack when opened: evidence.pdf, manifest.json and SHA256SUMS in a ZIP, stored with a 2-year retention date. */
export function ExportEvidenceDialog({ dealId, open, onOpenChange }: Props) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [saving, setSaving] = useState(false)
  const exportPack = useMutation({
    mutationFn: () => api.exportEvidencePack(dealId),
    onSuccess: (p) => {
      void queryClient.invalidateQueries({ queryKey: ['evidence'] })
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
      toast.success(`Evidence pack exported for ${p.deal_id}. EVIDENCE_PACK_EXPORTED is in the audit chain.`)
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not export the evidence pack. Try again.'),
  })
  const { mutate, reset, isIdle } = exportPack

  useEffect(() => {
    if (open && isIdle) mutate()
    if (!open) reset()
  }, [open, isIdle, mutate, reset])

  async function download(packId: string) {
    setSaving(true)
    try {
      await saveEvidencePack(packId, dealId)
      toast.success('Evidence pack downloaded')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not download the pack. Try again.')
    } finally {
      setSaving(false)
    }
  }

  const pack = exportPack.data
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <FileArchive className="size-4 text-brand" aria-hidden="true" />
            Evidence pack · {dealId}
          </DialogTitle>
          <DialogDescription>
            A ZIP with a PDF (deal summary, findings with the law quoted and the rule version, pre-sign warnings and overrides, the event timeline, the hash chain
            and a Merkle proof), manifest.json and SHA-256 sums. Stored with a 2-year retention date.
          </DialogDescription>
        </DialogHeader>

        {exportPack.isError ? (
          <ErrorState error={exportPack.error} onRetry={() => exportPack.mutate()} compact />
        ) : !pack ? (
          <div className="space-y-2.5 py-2" role="status" aria-label="Building the evidence pack">
            <Skeleton className="h-3.5 w-48" />
            <Skeleton className="h-3.5 w-full" />
            <Skeleton className="h-3.5 w-5/6" />
            <Skeleton className="h-3.5 w-2/3" />
          </div>
        ) : (
          <dl className="grid grid-cols-[130px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[13px] leading-5">
            <dt className="text-text-muted">Pack</dt>
            <dd className="font-mono text-xs leading-5 text-text">{pack.id}</dd>
            <dt className="text-text-muted">Exported</dt>
            <dd className="text-text">
              {formatDateTime(pack.created_at)} by {pack.created_by}
            </dd>
            <dt className="text-text-muted">Contents</dt>
            <dd className="text-text">
              {pack.findings} findings, {pack.events} events, {formatBytes(pack.size_bytes)}
            </dd>
            <dt className="text-text-muted">ZIP SHA-256</dt>
            <dd className="font-mono text-xs leading-5 break-all text-text">{pack.zip_sha256}</dd>
            <dt className="text-text-muted">Chain head</dt>
            <dd className="font-mono text-xs leading-5 text-text">{shortHash(pack.head_hash)}</dd>
            <dt className="text-text-muted">Merkle root</dt>
            <dd className="font-mono text-xs leading-5 text-text">{pack.merkle_root ? shortHash(pack.merkle_root) : '–'}</dd>
            <dt className="text-text-muted">Retained until</dt>
            <dd className="text-text">{formatDate(pack.retain_until)} (object lock)</dd>
          </dl>
        )}

        <DialogFooter>
          <Button
            variant="secondary"
            disabled={!pack}
            onClick={() => {
              if (!pack) return
              onOpenChange(false)
              navigate(`/evidence/verify?pack=${encodeURIComponent(pack.id)}`)
            }}
          >
            <ShieldCheck />
            Verify pack
          </Button>
          <Button disabled={!pack || saving} onClick={() => pack && void download(pack.id)}>
            {saving ? <LoaderCircle className="animate-spin" /> : <Download />}
            Download ZIP
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
