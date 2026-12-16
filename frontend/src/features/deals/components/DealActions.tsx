import { useQueryClient } from '@tanstack/react-query'
import { Copy, EllipsisVertical, FileArchive, FileDown, History, Link2, ListChecks, Loader2, MessageSquareText, QrCode, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { useNavigate } from 'react-router'

import { saveDealReport } from '@/features/evidence/download'

import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'

interface DealActionsProps {
  dealId: string
  onAskAssistant: () => void
  onOpenActivity: () => void
  onPreSign: () => void
  onEvidencePack: () => void
  onCustomerQr: () => void
}

async function copy(text: string, message: string) {
  try {
    await navigator.clipboard.writeText(text)
    toast.success(message)
  } catch {
    toast.error('Could not copy to the clipboard')
  }
}

/** Ask assistant, Export report and the more-actions menu. */
export function DealActions({ dealId, onAskAssistant, onOpenActivity, onPreSign, onEvidencePack, onCustomerQr }: DealActionsProps) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [reportBusy, setReportBusy] = useState(false)

  async function exportReport() {
    setReportBusy(true)
    try {
      await saveDealReport(dealId)
      toast.success(`Deal report for ${dealId} downloaded (PDF). DEAL_REPORT_EXPORTED is in the audit chain.`)
      void queryClient.invalidateQueries({ queryKey: ['audit', 'deal', dealId] })
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not export the deal report')
    } finally {
      setReportBusy(false)
    }
  }
  return (
    <>
      <Button variant="secondary" size="sm" onClick={onPreSign}>
        <ShieldCheck />
        Pre-sign check
      </Button>
      <Button variant="secondary" size="sm" onClick={onEvidencePack}>
        <FileArchive />
        Export evidence pack
      </Button>
      <Button variant="secondary" size="sm" onClick={onCustomerQr}>
        <QrCode />
        Customer QR
      </Button>
      <Button variant="secondary" size="sm" onClick={onAskAssistant}>
        <MessageSquareText />
        Ask assistant
      </Button>
      <Button variant="secondary" size="sm" onClick={exportReport} disabled={reportBusy} aria-busy={reportBusy}>
        {reportBusy ? <Loader2 className="animate-spin" /> : <FileDown />}
        Export report
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="secondary" size="icon-sm" aria-label="More actions">
            <EllipsisVertical />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-56">
          <DropdownMenuItem onSelect={() => copy(dealId, `Copied ${dealId}`)}>
            <Copy /> Copy deal ID
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => copy(window.location.href, 'Link copied')}>
            <Link2 /> Copy link
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => navigate({ pathname: '/queue', search: `?tab=all&q=${encodeURIComponent(dealId)}` })}>
            <ListChecks /> Findings in review queue
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={onOpenActivity}>
            <History /> Audit activity
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  )
}
