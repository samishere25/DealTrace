import { Send, Sparkles } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { useSession } from '@/app/session'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useAskDealTrace } from '@/features/agent/askContext'
import { questionsFor } from '@/features/agent/groupQuestions'

/** The dashboard's way into Ask DealTrace: type a question or pick one for your role; the answer opens in the panel. */
export function AskDealTraceCard() {
  const { askNow } = useAskDealTrace()
  const session = useSession()
  const questions = questionsFor(session.status === 'signed_in' ? session.user.roles : [])
  const [draft, setDraft] = useState('')

  function submit(e: FormEvent) {
    e.preventDefault()
    if (draft.trim().length < 2) return
    askNow(draft.trim())
    setDraft('')
  }

  return (
    <section aria-labelledby="ask-dealtrace-title" className="rounded-lg border bg-card p-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:gap-6">
        <div className="min-w-0 lg:w-72 lg:shrink-0">
          <h2 id="ask-dealtrace-title" className="flex items-center gap-1.5 text-base leading-6 font-semibold text-text">
            <Sparkles className="size-4 text-brand" aria-hidden="true" />
            Ask DealTrace
          </h2>
          <p className="text-xs leading-4 text-text-muted">Questions about your queue, rooftops, deals and rules. Read-only; you decide.</p>
        </div>
        <div className="min-w-0 flex-1 space-y-2">
          <form onSubmit={submit} className="flex items-center gap-2">
            <Input
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="For example: which deals need attention this week?"
              aria-label="Ask DealTrace a question"
              maxLength={2000}
              className="h-8 text-[13px]"
            />
            <Button type="submit" size="sm" disabled={draft.trim().length < 2}>
              <Send />
              Ask
            </Button>
          </form>
          <div className="flex flex-wrap gap-1.5">
            {questions.map((q) => (
              <Button key={q} variant="secondary" size="xs" onClick={() => askNow(q)}>
                {q}
              </Button>
            ))}
          </div>
        </div>
      </div>
    </section>
  )
}
