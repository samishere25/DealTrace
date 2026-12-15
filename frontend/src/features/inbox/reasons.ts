/**
 * Why an AI draft was closed, in plain words. The validation chain writes codes like
 * "auto:needs_new_check (the data model has no field for …)"; a reviewer writes a sentence.
 */
const AUTO: Record<string, string> = {
  needs_new_check: 'DealTrace has no check that can test this yet',
  quote_mismatch: 'the quoted law text was not found in the stored law',
  duplicate: 'an active rule already covers this',
  superseded: 'a newer draft of the same rule replaced it',
}

export function reasonText(reason: string | null | undefined): string {
  const raw = (reason ?? '').trim()
  if (!raw) return ''
  const auto = /^auto:([a-z_]+)\s*(?:\(([\s\S]*)\))?$/.exec(raw)
  if (!auto) return `Reviewer: ${raw}`
  const code = auto[1] ?? ''
  const why = AUTO[code] ?? code.replace(/_/g, ' ')
  const detail = auto[2]?.trim()
  return `Closed automatically: ${why}.${detail ? ` ${detail.charAt(0).toUpperCase()}${detail.slice(1)}` : ''}`
}
