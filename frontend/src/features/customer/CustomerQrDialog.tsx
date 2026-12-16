import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Globe, LoaderCircle, Laptop, MessageCircle, MessageSquareText, QrCode, Ban } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'

import { useCan } from '@/app/permissions'
import { ErrorState } from '@/components/common/ErrorState'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { LANGS, linkWithLang, smsHref, whatsAppHref, type Lang } from '@/features/customer/i18n'
import { onThisComputer, phoneBaseUrl } from '@/features/customer/links'
import { api } from '@/lib/api'
import { formatDate, formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type * as G from '@/types/api.gen'

interface Props {
  dealId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

const STATUS_STYLE: Record<string, string> = {
  active: 'bg-success/10 text-success',
  expired: 'bg-muted text-text-muted',
  revoked: 'bg-sev-critical/10 text-sev-critical',
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    toast.success('Customer link copied')
  } catch {
    toast.error('Could not copy to the clipboard')
  }
}

const SHOWN = 3

/** Active links first, each group newest first. */
function sortedLinks<T extends { status: string; created_at: string }>(links: readonly T[]): T[] {
  return [...links].sort((a, b) => Number(b.status === 'active') - Number(a.status === 'active') || b.created_at.localeCompare(a.created_at))
}

function countActive(links: readonly { status: string }[]): number {
  return links.filter((l) => l.status === 'active').length
}

/** The SVG comes from our own API (reportlab's QR widget); it is shown as an image, never inserted as markup. */
function qrDataUrl(svg: string): string {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

/** Customer QR: a random link to a plain-English page about this deal. 30 days, revocable, shown once. */
export function CustomerQrDialog({ dealId, open, onOpenChange }: Props) {
  const queryClient = useQueryClient()
  // Sharing a deal with the customer is for compliance and this rooftop's F&I manager; others can see the links.
  const canShare = useCan('add_finding_notes')
  const links = useQuery({ queryKey: ['customer-links', dealId], queryFn: () => api.listCustomerLinks(dealId), enabled: open })
  const create = useMutation({
    mutationFn: () => api.createCustomerLink(dealId, phoneBaseUrl(window.location, import.meta.env.VITE_LAN_IP)),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['customer-links', dealId] })
      toast.success('Customer link created. It works for 30 days unless you turn it off.')
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not create the link. Try again.'),
  })
  const revoke = useMutation({
    mutationFn: (id: string) => api.revokeCustomerLink(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['customer-links', dealId] })
      toast.success('Link turned off. The customer page now says it has expired.')
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not turn the link off. Try again.'),
  })

  const fresh: G.NewCustomerLink | undefined = create.data
  // The language the customer reads: the QR code, the sent link and the laptop view all carry it.
  const [lang, setLang] = useState<Lang>('en')
  // Newest first, active before the rest; only the first few unless the reviewer asks for all.
  const [showAll, setShowAll] = useState(false)
  const shared = fresh ? linkWithLang(fresh.url, lang) : ''
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        onOpenChange(o)
        if (!o) create.reset()
      }}
    >
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <QrCode className="size-4 text-brand" aria-hidden="true" />
            Customer QR · {dealId}
          </DialogTitle>
          <DialogDescription>
            The customer scans this to read the deal on their phone in their own language (English, Spanish, Chinese, Vietnamese, Korean, Tagalog, Hindi or Punjabi): vehicle, each add-on marked optional, cash price, APR, term, monthly payment,
            total of payments and the 3-day notice. No findings, buy rate, markup, staff notes or full names.
          </DialogDescription>
        </DialogHeader>

        {fresh ? (
          <div className="flex flex-col items-center gap-3 rounded-md border bg-surface p-4">
            <img src={qrDataUrl(fresh.qr_svgs[lang] ?? fresh.qr_svg)} alt={`QR code for the customer page of ${dealId}`} className="size-48 rounded bg-white p-2" />
            <div className="flex items-center gap-2 text-xs">
              <label htmlFor={`qr-lang-${dealId}`} className="text-text-muted">
                Customer's language
              </label>
              <Select value={lang} onValueChange={(v) => setLang(v as Lang)}>
                <SelectTrigger id={`qr-lang-${dealId}`} size="sm" className="w-48">
                  <Globe className="text-text-muted" aria-hidden="true" />
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {LANGS.map((l) => (
                    <SelectItem key={l.value} value={l.value}>
                      <span lang={l.value}>{l.label}</span>
                      {l.label !== l.english && <span className="text-text-muted">· {l.english}</span>}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <p className="max-w-full font-mono text-xs leading-4 break-all text-text">{shared}</p>
            <div className="flex flex-wrap justify-center gap-2">
              <Button variant="secondary" size="sm" onClick={() => void copy(shared)}>
                <Copy />
                Copy link
              </Button>
              <Button variant="secondary" size="sm" asChild>
                <a href={smsHref(fresh.url, lang)}>
                  <MessageSquareText />
                  Text it
                </a>
              </Button>
              <Button variant="secondary" size="sm" asChild>
                <a href={whatsAppHref(fresh.url, lang)} target="_blank" rel="noreferrer">
                  <MessageCircle />
                  WhatsApp
                </a>
              </Button>
              <Button variant="secondary" size="sm" asChild>
                <a href={onThisComputer(shared, window.location.origin)} target="_blank" rel="noreferrer">
                  <Laptop />
                  Open on this laptop
                </a>
              </Button>
            </div>
            <p className="text-center text-xs leading-4 text-text-muted">
              Expires {formatDate(fresh.expires_at)}. The link is shown only now; DealTrace keeps only its hash. The QR code, Text it, WhatsApp and
              the laptop view carry the language chosen above (English follows the phone's language); the customer can switch on the page. The phone must be on the same Wi-Fi as
              this computer.
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            <Button onClick={() => create.mutate()} disabled={create.isPending || !canShare} className="self-start">
              {create.isPending ? <LoaderCircle className="animate-spin" /> : <QrCode />}
              Create customer link
            </Button>
            {!canShare && <NoPermissionNote action="add_finding_notes" />}
          </div>
        )}

        <section aria-label="Links for this deal" className="space-y-2">
          <h3 className="text-xs font-medium text-text">Links for this deal</h3>
          {links.isError ? (
            <ErrorState error={links.error} onRetry={() => void links.refetch()} compact />
          ) : links.isPending ? (
            <div className="space-y-2" role="status" aria-label="Loading links">
              <Skeleton className="h-8 w-full" />
              <Skeleton className="h-8 w-full" />
            </div>
          ) : links.data.length === 0 ? (
            <p className="rounded-md border border-dashed px-3 py-3 text-center text-xs text-text-muted">No customer link yet.</p>
          ) : (
            <>
            <ul className="divide-y rounded-md border">
              {(showAll ? sortedLinks(links.data) : sortedLinks(links.data).slice(0, SHOWN)).map((l) => (
                <li key={l.id} className="flex items-center gap-3 px-3 py-2">
                  <span className={cn('inline-flex h-5 items-center rounded px-1.5 text-[11px] font-medium capitalize', STATUS_STYLE[l.status] ?? 'bg-muted')}>
                    {l.status}
                  </span>
                  <p className="min-w-0 flex-1 text-xs leading-4 text-text-muted">
                    Created {formatDateTime(l.created_at)} by {l.created_by} · {l.status === 'revoked' && l.revoked_at ? `turned off ${formatDateTime(l.revoked_at)}` : `expires ${formatDate(l.expires_at)}`}
                  </p>
                  {l.status === 'active' && (
                    <Button variant="ghost" size="sm" disabled={revoke.isPending || !canShare} onClick={() => revoke.mutate(l.id)}>
                      <Ban />
                      Turn off
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {links.data.length > SHOWN && (
              <Button variant="ghost" size="sm" className="self-start" onClick={() => setShowAll((v) => !v)}>
                {showAll ? 'Show fewer' : `Show all ${links.data.length} links (${countActive(links.data)} active)`}
              </Button>
            )}
            </>
          )}
        </section>
      </DialogContent>
    </Dialog>
  )
}
