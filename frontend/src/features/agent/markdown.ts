/**
 * A small markdown reader for assistant answers: headings in bold, paragraphs, bullet lists,
 * **bold** text and citations. It tolerates half-finished text, because answers stream in.
 */

export type Citation =
  | { kind: 'finding'; id: string }
  | { kind: 'event'; id: string }
  | { kind: 'rule'; id: string }
  | { kind: 'version'; version: number }
  | { kind: 'deal'; id: string }

export type Inline = { kind: 'text'; text: string } | { kind: 'bold'; text: string } | { kind: 'cite'; cite: Citation; raw: string }

export type Block = { kind: 'heading'; text: string } | { kind: 'paragraph'; inline: Inline[] } | { kind: 'list'; items: Inline[][] }

const INLINE = /\*\*(.+?)\*\*|\[(F-\d+)\]|\[event (E-\d+|\d+)\]|\[rule ([A-Z0-9][A-Z0-9._-]*)(?: v\d+)?\]|\[v(\d+)\]|\b(F-\d{3,})\b|\[(DT-\d+)\]|\b(DT-\d{4,})\b/g

export function parseInline(text: string): Inline[] {
  const out: Inline[] = []
  let last = 0
  for (const m of text.matchAll(INLINE)) {
    const index = m.index ?? 0
    if (index > last) out.push({ kind: 'text', text: text.slice(last, index) })
    if (m[1] !== undefined) out.push({ kind: 'bold', text: m[1] })
    else if (m[2]) out.push({ kind: 'cite', cite: { kind: 'finding', id: m[2] }, raw: m[0] })
    else if (m[3]) out.push({ kind: 'cite', cite: { kind: 'event', id: m[3] }, raw: m[0] })
    else if (m[4]) out.push({ kind: 'cite', cite: { kind: 'rule', id: m[4] }, raw: m[0] })
    else if (m[5]) out.push({ kind: 'cite', cite: { kind: 'version', version: Number(m[5]) }, raw: m[0] })
    else if (m[6]) out.push({ kind: 'cite', cite: { kind: 'finding', id: m[6] }, raw: m[0] })
    else if (m[7]) out.push({ kind: 'cite', cite: { kind: 'deal', id: m[7] }, raw: m[0] })
    else if (m[8]) out.push({ kind: 'cite', cite: { kind: 'deal', id: m[8] }, raw: m[0] })
    last = index + m[0].length
  }
  if (last < text.length) out.push({ kind: 'text', text: text.slice(last) })
  return out
}

/**
 * The model sometimes writes F‑2292 with a Unicode hyphen (non-breaking, en dash, minus) or pads a citation as
 * [ F-2292 ]. Both read the same to a person, so turn them back into the plain form and the citation still links.
 */
export function normaliseCitations(text: string): string {
  return text
    .replace(/\b(F|DT|E)[‐-―−](?=\d)/g, '$1-')
    // 【F-2292】 is the model's own citation style, and [**F-2292**] a bold one: both mean [F-2292].
    .replace(/【([^【】\n]{1,80})】/g, '[$1]')
    .replace(/\[\*\*([^*\]\n]{1,80})\*\*\]/g, '[$1]')
    .replace(/\[\s+((?:F|DT|E)-\d+)\s*\]|\[\s*((?:F|DT|E)-\d+)\s+\]/g, (_m, a?: string, b?: string) => `[${a ?? b ?? ''}]`)
}

export function parseBlocks(raw: string): Block[] {
  const text = normaliseCitations(raw)
  const blocks: Block[] = []
  let list: Inline[][] | null = null
  for (const line of text.split('\n')) {
    const bullet = /^- (.*)$/.exec(line)
    if (bullet) {
      list ??= []
      list.push(parseInline(bullet[1] ?? ''))
      if (blocks[blocks.length - 1]?.kind !== 'list') blocks.push({ kind: 'list', items: list })
      continue
    }
    list = null
    if (line.trim() === '') continue
    const heading = /^\*\*([^*]+)\*\*$/.exec(line.trim())
    // A whole line in _underscores_ or *single asterisks* is a note (italic in markdown): shown as plain text.
    const note = /^_(.+)_$/.exec(line.trim()) ?? /^\*([^*].*[^*])\*$/.exec(line.trim())
    blocks.push(
      heading
        ? { kind: 'heading', text: heading[1] ?? '' }
        : { kind: 'paragraph', inline: parseInline(note ? (note[1] ?? '') : line) },
    )
  }
  return blocks
}

/** Where a citation points; null for an event or a version cited without a deal (Ask DealTrace, the group assistant). */
export function citationHref(cite: Citation, dealId: string | null): string | null {
  switch (cite.kind) {
    case 'finding':
      return `/findings/${cite.id}`
    case 'deal':
      return `/deals/${cite.id}`
    case 'event':
      return dealId ? `/deals/${dealId}?tab=timeline#event-${/^\d+$/.test(cite.id) ? `seq-${cite.id}` : cite.id}` : null
    case 'rule':
      return `/rules/${cite.id}/blast-radius`
    case 'version':
      return dealId ? `/deals/${dealId}?tab=timeline&v=${cite.version}` : null
  }
}
