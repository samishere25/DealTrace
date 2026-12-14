import { describe, expect, it } from 'vitest'

import { citationHref, normaliseCitations, parseBlocks, parseInline } from '@/features/agent/markdown'
import { fixtures as seed } from '@/test/fixtures'

describe('parseInline', () => {
  it('finds the four kinds of citation and bold text', () => {
    const nodes = parseInline('**Summary** – see [F-2291], [event E-1043], [rule CA-CARS-ADDON-01] and [v2].')
    expect(nodes.filter((n) => n.kind === 'cite').map((n) => (n.kind === 'cite' ? n.cite : null))).toEqual([
      { kind: 'finding', id: 'F-2291' },
      { kind: 'event', id: 'E-1043' },
      { kind: 'rule', id: 'CA-CARS-ADDON-01' },
      { kind: 'version', version: 2 },
    ])
    expect(nodes[0]).toEqual({ kind: 'bold', text: 'Summary' })
  })

  it('leaves unfinished text alone while streaming', () => {
    expect(parseInline('see [F-22')).toEqual([{ kind: 'text', text: 'see [F-22' }])
    expect(parseInline('**Summ')).toEqual([{ kind: 'text', text: '**Summ' }])
  })

  it('does not treat other brackets as citations', () => {
    expect(parseInline('[note] and [v] and [F-]')).toEqual([{ kind: 'text', text: '[note] and [v] and [F-]' }])
  })
})

describe('parseBlocks', () => {
  it('reads headings, paragraphs and bullet lists', () => {
    const blocks = parseBlocks('**Summary** – Text [F-1].\n\n**Key points**\n- one [v2]\n- two\n\n**Suggested next steps**\n- do it')
    expect(blocks.map((b) => b.kind)).toEqual(['paragraph', 'heading', 'list', 'heading', 'list'])
    const list = blocks[2]
    expect(list?.kind === 'list' && list.items).toHaveLength(2)
  })

  it('parses the whole hero answer into three sections with 4 and 3 bullets', () => {
    const hero = seed.agent_summaries.find((s) => s.deal_id === 'DT-10482')!
    const text = ['**Summary:** ' + hero.summary, '', '**Key points:**', ...hero.key_points.map((k) => `- ${k}`), '', '**Suggested next steps:**', ...hero.suggested_actions.map((a) => `- ${a}`)].join('\n')
    const blocks = parseBlocks(text)
    expect(blocks.map((b) => b.kind)).toEqual(['paragraph', 'heading', 'list', 'heading', 'list'])
    expect(blocks.filter((b) => b.kind === 'list').map((b) => (b.kind === 'list' ? b.items.length : 0))).toEqual([4, 3])
  })
})

describe('citationHref', () => {
  it('points each citation at its record', () => {
    expect(citationHref({ kind: 'finding', id: 'F-2291' }, 'DT-10482')).toBe('/findings/F-2291')
    expect(citationHref({ kind: 'event', id: 'E-1043' }, 'DT-10482')).toBe('/deals/DT-10482?tab=timeline#event-E-1043')
    expect(citationHref({ kind: 'rule', id: 'CA-CARS-ADDON-01' }, 'DT-10482')).toBe('/rules/CA-CARS-ADDON-01/blast-radius')
    expect(citationHref({ kind: 'version', version: 2 }, 'DT-10482')).toBe('/deals/DT-10482?tab=timeline&v=2')
  })
})

describe('citations in the backend format', () => {
  it('reads event numbers and dotted rule keys with a version', () => {
    const nodes = parseInline('See [event 7] and [rule CA.CARS.LOWER_PAYMENT_WARNING v1] and [rule DT.POLICY.PAYMENT_MASKING].')
    expect(nodes.filter((n) => n.kind === 'cite').map((n) => (n.kind === 'cite' ? n.cite : null))).toEqual([
      { kind: 'event', id: '7' },
      { kind: 'rule', id: 'CA.CARS.LOWER_PAYMENT_WARNING' },
      { kind: 'rule', id: 'DT.POLICY.PAYMENT_MASKING' },
    ])
  })

  it('links an event number to that event on the timeline', () => {
    expect(citationHref({ kind: 'event', id: '7' }, 'DT-10482')).toBe('/deals/DT-10482?tab=timeline#event-seq-7')
  })
})

describe('offline answers', () => {
  it('shows the offline note without its underscores', () => {
    const blocks = parseBlocks('_Offline answer: built from DealTrace records without the language model._\n\n**Summary:** DT-10482 has 4 open findings.')
    expect(blocks[0]).toEqual({ kind: 'paragraph', inline: [{ kind: 'text', text: 'Offline answer: built from DealTrace records without the language model.' }] })
  })
})

describe('italic notes', () => {
  it('shows a line in single asterisks as plain text, and keeps bold headings', () => {
    const blocks = parseBlocks('*Note: evidence is in the Timeline tab.*\n**Summary**')
    expect(blocks[0]).toEqual({ kind: 'paragraph', inline: [{ kind: 'text', text: 'Note: evidence is in the Timeline tab.' }] })
    expect(blocks[1]).toEqual({ kind: 'heading', text: 'Summary' })
  })
})

describe('bare finding ids', () => {
  it('links F-2293 written without brackets, and leaves other words alone', () => {
    const nodes = parseInline('F-2293 was flagged; F-1 and AF-2293x are not ids.')
    expect(nodes[0]).toEqual({ kind: 'cite', cite: { kind: 'finding', id: 'F-2293' }, raw: 'F-2293' })
    expect(nodes.filter((n) => n.kind === 'cite')).toHaveLength(1)
  })
})

describe('deal citations (Ask DealTrace)', () => {
  it('links [DT-10482] and a bare DT-10482 to the deal, and leaves short numbers alone', () => {
    const nodes = parseInline('See [DT-10482] and DT-10511; DT-12 is not a deal.')
    expect(nodes.filter((n) => n.kind === 'cite').map((n) => (n.kind === 'cite' ? n.cite : null))).toEqual([
      { kind: 'deal', id: 'DT-10482' },
      { kind: 'deal', id: 'DT-10511' },
    ])
    expect(citationHref({ kind: 'deal', id: 'DT-10482' }, null)).toBe('/deals/DT-10482')
  })

  it('gives no link for an event or a version cited without a deal', () => {
    expect(citationHref({ kind: 'event', id: '7' }, null)).toBeNull()
    expect(citationHref({ kind: 'version', version: 2 }, null)).toBeNull()
    expect(citationHref({ kind: 'finding', id: 'F-2291' }, null)).toBe('/findings/F-2291')
  })
})

describe('citations written with Unicode hyphens', () => {
  it('links F‑2292 and DT‑10482 the same as the plain form, and unpads [ F-2292 ]', () => {
    const answer = 'F‑2292 – Deal DT‑10482, high severity [ F‑2292 ]. Next: F–2296.'
    expect(normaliseCitations(answer)).toBe('F-2292 – Deal DT-10482, high severity [F-2292]. Next: F-2296.')
    const [block] = parseBlocks(answer)
    const cites = block?.kind === 'paragraph' ? block.inline.filter((n) => n.kind === 'cite').map((n) => (n.kind === 'cite' ? n.cite : null)) : []
    expect(cites).toEqual([
      { kind: 'finding', id: 'F-2292' },
      { kind: 'deal', id: 'DT-10482' },
      { kind: 'finding', id: 'F-2292' },
      { kind: 'finding', id: 'F-2296' },
    ])
  })

  it('reads 【F-2292】 and [**F-2292**] as the citation [F-2292]', () => {
    expect(normaliseCitations('Exposure is $27,324.88【DT-10482】 per [**F-2292**] and 【§1784.41(d)】.')).toBe(
      'Exposure is $27,324.88[DT-10482] per [F-2292] and [§1784.41(d)].',
    )
  })

  it('leaves ordinary dashes and words with Unicode hyphens alone', () => {
    expect(normaliseCitations('Add‑on – a range 10–20')).toBe('Add‑on – a range 10–20')
  })
})
