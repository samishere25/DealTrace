import { api } from '@/lib/api'

/** Saves an evidence pack ZIP through the browser (a signed-in request, so no token ever appears in a URL). */
export async function saveEvidencePack(packId: string, dealId: string): Promise<void> {
  const blob = await api.downloadEvidencePack(packId)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `evidence-pack-${dealId}-${packId.slice(0, 8)}.zip`
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}
