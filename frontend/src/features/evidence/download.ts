import { api } from '@/lib/api'

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** Saves an evidence pack ZIP through the browser (a signed-in request, so no token ever appears in a URL). */
export async function saveEvidencePack(packId: string, dealId: string): Promise<void> {
  saveBlob(await api.downloadEvidencePack(packId), `evidence-pack-${dealId}-${packId.slice(0, 8)}.zip`)
}

/** Saves the shareable deal report PDF. */
export async function saveDealReport(dealId: string): Promise<void> {
  saveBlob(await api.downloadDealReport(dealId), `deal-report-${dealId}.pdf`)
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}
