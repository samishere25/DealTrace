/**
 * Helpers for the review assistant's answers. The answers themselves stream from the backend (src/lib/api.ts,
 * streamAssistant): tool steps first, then the text, then a done event naming the model and whether the answer was
 * live or cached. When Gemini cannot answer the stream ends in an error instead.
 */

export type { AssistantEvent } from '@/lib/api'

export const SUGGESTED_QUESTIONS: readonly string[] = ['Why is the service contract flagged?', 'What is the refund exposure?', 'What should I do?']

/** The bullets under "Suggested next steps" in a case summary, without the leading dash. */
export function suggestedSteps(markdown: string): string[] {
  const lines = markdown.split('\n')
  const start = lines.findIndex((l) => /^\s*(?:-\s*)?\*\*suggested next steps:?\*\*:?\s*$/i.test(l))
  if (start < 0) return []
  const out: string[] = []
  for (const line of lines.slice(start + 1)) {
    const t = line.trim()
    if (t === '' && out.length === 0) continue
    const m = /^[-*]\s+(.+)$/.exec(t)
    if (!m?.[1]) break
    out.push(m[1].trim())
  }
  return out
}

export type AnswerSource = 'live' | 'cached'

/** How an answer was produced, for the badge in the panel header. */
export function sourceLabel(source: AnswerSource | undefined, model: string | null | undefined): string {
  switch (source) {
    case 'live':
      return model ? `Gemini · ${model}` : 'Gemini'
    case 'cached':
      return 'Cached answer'
    default:
      return 'Connecting'
  }
}
