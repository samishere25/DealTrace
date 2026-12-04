import { useMutation, useQuery } from '@tanstack/react-query'
import { CircleAlert, CircleCheck, Download, FileArchive, LoaderCircle, ShieldCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { toast } from 'sonner'

import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { LoadingTable } from '@/components/common/LoadingTable'
import { PageHeader } from '@/components/common/PageHeader'
import { SectionCard } from '@/components/common/SectionCard'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatBytes, saveEvidencePack } from '@/features/evidence/download'
import { api } from '@/lib/api'
import { formatDate, formatDateTime, shortHash } from '@/lib/format'
import { cn } from '@/lib/utils'

function VerifyResult({ packId }: { packId: string }) {
  const verify = useMutation({
    mutationFn: () => api.verifyEvidencePack(packId),
    onSuccess: (v) =>
      v.status === 'verified' ? toast.success(`Pack verified: ${v.checks.length} checks passed`) : toast.error('Mismatch: the pack does not match its export record'),
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not verify the pack. Try again.'),
  })
  const { mutate, reset } = verify
  useEffect(() => {
    reset()
    mutate()
  }, [packId, mutate, reset])

  if (verify.isError) return <ErrorState error={verify.error} onRetry={() => verify.mutate()} compact />
  const v = verify.data
  if (!v || verify.isPending) {
    return (
      <div className="space-y-3" role="status" aria-label="Verifying the pack">
        <Skeleton className="h-16 w-full" />
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <Skeleton key={i} className="h-4 w-full" />
        ))}
      </div>
    )
  }
  const ok = v.status === 'verified'
  return (
    <div className="space-y-3">
      <div
        className={cn('flex items-center gap-3 rounded-md border px-4 py-3', ok ? 'border-success/30 bg-success/10' : 'border-sev-critical/30 bg-sev-critical/10')}
        role="status"
        aria-live="polite"
      >
        {ok ? <CircleCheck className="size-6 text-success" aria-hidden="true" /> : <CircleAlert className="size-6 text-sev-critical" aria-hidden="true" />}
        <div className="min-w-0 flex-1">
          <p className="text-lg leading-6 font-semibold text-text">{ok ? 'Verified' : 'Mismatch'}</p>
          <p className="text-xs leading-4 text-text-muted">
            {v.deal_id} · checked {formatDateTime(v.verified_at)} · retained until {formatDate(v.retain_until)}
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => verify.mutate()}>
          <ShieldCheck />
          Verify again
        </Button>
      </div>
      <ul className="divide-y rounded-md border">
        {v.checks.map((c) => (
          <li key={c.name} className="flex items-start gap-2.5 px-3 py-2.5">
            {c.ok ? (
              <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" aria-label="Passed" />
            ) : (
              <CircleAlert className="mt-0.5 size-4 shrink-0 text-sev-critical" aria-label="Failed" />
            )}
            <div className="min-w-0">
              <p className="text-sm font-medium text-text">{c.name}</p>
              <p className="text-xs leading-4 break-words text-text-muted">{c.detail}</p>
            </div>
          </li>
        ))}
      </ul>
      {!ok && (
        <p className="text-xs leading-4 text-text-muted">
          The exported version stays locked in storage until its retention date, so the original can always be recovered and compared.
        </p>
      )}
    </div>
  )
}

/** Verify pack: pick an exported evidence pack and check it against what was recorded when it was exported. */
export function VerifyPackPage() {
  const [params, setParams] = useSearchParams()
  const selected = params.get('pack')
  const packs = useQuery({ queryKey: ['evidence', 'packs'], queryFn: () => api.listEvidencePacks() })
  const [saving, setSaving] = useState<string | null>(null)

  function select(id: string) {
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      next.set('pack', id)
      return next
    })
  }

  async function download(id: string, dealId: string) {
    setSaving(id)
    try {
      await saveEvidencePack(id, dealId)
      toast.success('Evidence pack downloaded')
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not download the pack. Try again.')
    } finally {
      setSaving(null)
    }
  }

  const current = packs.data?.find((p) => p.id === selected)
  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: 'Compliance' }, { label: 'Verify pack' }]}
        title="Verify pack"
        subtitle="Read an evidence pack back from storage and check its hash, its retention, every file, the deal's hash chain and the Merkle proof."
      />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_440px]">
        <SectionCard title="Exported packs" description="Newest first. Export a pack from a deal page." flush>
          {packs.isError ? (
            <ErrorState error={packs.error} onRetry={() => void packs.refetch()} compact />
          ) : packs.isPending ? (
            <LoadingTable columns={4} rows={4} framed={false} />
          ) : packs.data.length === 0 ? (
            <EmptyState icon={FileArchive} title="No evidence pack has been exported yet." action={{ label: 'Open DT-10482', to: '/deals/DT-10482' }} compact />
          ) : (
            <ul className="divide-y">
              {packs.data.map((p) => (
                <li key={p.id} className={cn('flex flex-wrap items-center gap-3 px-4 py-2.5', p.id === selected && 'bg-brand-subtle')}>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm text-text">
                      <Link to={`/deals/${p.deal_id}`} className="font-medium hover:underline">
                        {p.deal_id}
                      </Link>{' '}
                      <span className="font-mono text-xs text-text-muted">{p.id.slice(0, 8)}</span>
                    </p>
                    <p className="text-xs leading-4 text-text-muted">
                      {formatDateTime(p.created_at)} · {p.created_by} · {formatBytes(p.size_bytes)} · SHA-256 {shortHash(p.zip_sha256)}
                    </p>
                  </div>
                  <Button variant="ghost" size="sm" disabled={saving === p.id} onClick={() => void download(p.id, p.deal_id)} aria-label={`Download pack ${p.id.slice(0, 8)}`}>
                    {saving === p.id ? <LoaderCircle className="animate-spin" /> : <Download />}
                  </Button>
                  <Button variant={p.id === selected ? 'default' : 'secondary'} size="sm" onClick={() => select(p.id)}>
                    <ShieldCheck />
                    Verify
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </SectionCard>
        <SectionCard title="Result" description={current ? `${current.deal_id} · pack ${current.id.slice(0, 8)}` : 'Choose a pack to verify'}>
          {selected ? (
            <VerifyResult packId={selected} />
          ) : (
            <EmptyState icon={ShieldCheck} title="Choose Verify on a pack to check it." compact />
          )}
        </SectionCard>
      </div>
    </>
  )
}
