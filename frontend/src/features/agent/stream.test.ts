import { describe, expect, it } from 'vitest'

import { sourceLabel, suggestedSteps } from '@/features/agent/stream'
import { reducer, newAssistant, type Message } from '@/features/agent/useAssistant'

const SUMMARY = [
  '**Summary:** DT-10482 had a GAP waiver and a service contract added after the price was agreed [v2].',
  '',
  '**Key points:**',
  '- [F-2291] Add-on added after terms were accepted [rule DT.POLICY.ADDON_AFTER_TERMS_ACCEPTED v1].',
  '- [F-2292] Term extended from 60 to 72 months [event 6].',
  '',
  '**Suggested next steps:**',
  '- Confirm the customer asked for both products.',
  '- Fix the deal before funding if consent is missing.',
].join('\n')

describe('suggestedSteps', () => {
  it('reads the bullets under Suggested next steps', () => {
    expect(suggestedSteps(SUMMARY)).toEqual(['Confirm the customer asked for both products.', 'Fix the deal before funding if consent is missing.'])
  })

  it('accepts the heading without a colon and stops at the next block', () => {
    expect(suggestedSteps('**Suggested next steps**\n- One\n- Two\n\nMore text')).toEqual(['One', 'Two'])
  })

  it('is empty when there is no such section, or while it is still streaming in', () => {
    expect(suggestedSteps('**Summary:** nothing to do.')).toEqual([])
    expect(suggestedSteps('**Suggested next')).toEqual([])
  })
})

describe('sourceLabel', () => {
  it('says how the answer was produced', () => {
    expect(sourceLabel('live', 'mistral-medium-latest')).toBe('Live model · mistral-medium-latest')
    expect(sourceLabel('cached', null)).toBe('Cached answer')
    expect(sourceLabel('fallback', null)).toBe('Model unavailable · built from the deal record')
    expect(sourceLabel(undefined, undefined)).toBe('Connecting')
  })
})

describe('assistant reducer', () => {
  const start: Message[] = [newAssistant('summary', 'summary', null)]

  it('shows tool steps, then streamed text, then the done details', () => {
    let s = reducer(start, { type: 'event', id: 'summary', event: { type: 'tool', name: 'get_findings', label: 'Reading findings' } })
    s = reducer(s, { type: 'event', id: 'summary', event: { type: 'tool', name: 'lookup_rule', label: 'Looking up the rule' } })
    s = reducer(s, { type: 'event', id: 'summary', event: { type: 'token', text: 'Hello ' } })
    s = reducer(s, { type: 'event', id: 'summary', event: { type: 'token', text: 'there' } })
    s = reducer(s, { type: 'event', id: 'summary', event: { type: 'done', model: 'm', latency_ms: 1200, tools_used: ['get_findings'], source: 'live' } })
    const m = s[0]
    expect(m?.role === 'assistant' && m).toMatchObject({ text: 'Hello there', status: 'done', latency_ms: 1200, source: 'live', model: 'm' })
    expect(m?.role === 'assistant' && m.steps.every((x) => x.done)).toBe(true)
  })

  it('marks a failed answer with its message, and Regenerate starts it again', () => {
    let s = reducer(start, { type: 'fail', id: 'summary', error: 'Cannot reach the DealTrace API.' })
    expect(s[0]).toMatchObject({ status: 'error', error: 'Cannot reach the DealTrace API.' })
    s = reducer(s, { type: 'reset', id: 'summary' })
    expect(s[0]).toMatchObject({ status: 'streaming', text: '', question: null })
  })

  it('finishes a stream that ended without a done event', () => {
    const s = reducer(start, { type: 'finish', id: 'summary' })
    expect(s[0]).toMatchObject({ status: 'done' })
  })
})
