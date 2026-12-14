import { MessageSquarePlus, Send, Sparkles } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'

import { useSession } from '@/app/session'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { AskDealTraceContext, type AskDealTraceApi } from '@/features/agent/askContext'
import { AssistantMessageView } from '@/features/agent/components/AssistantMessageView'
import { questionsFor } from '@/features/agent/groupQuestions'
import { sourceLabel } from '@/features/agent/stream'
import { useAssistant } from '@/features/agent/useAssistant'
import { cn } from '@/lib/utils'

const NO_TARGETS: never[] = []
const noop = () => undefined

/**
 * Ask DealTrace: the group assistant, a 480px right sheet that opens from the top bar on every page (and from the
 * dashboard card). It answers about everything the user can see (queue, rooftops, deals, rules, law) with read-only
 * tools, and links every finding and deal it names. The conversation stays while the user moves between pages.
 */
export function AskDealTraceProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const assistant = useAssistant(null)
  const { ask, busy } = assistant

  const askNow = useCallback(
    (question: string) => {
      setOpen(true)
      if (!busy) ask(question)
    },
    [ask, busy],
  )
  const api = useMemo<AskDealTraceApi>(() => ({ open, setOpen, askNow }), [open, askNow])

  return (
    <AskDealTraceContext.Provider value={api}>
      {children}
      <AskDealTracePanel open={open} onOpenChange={setOpen} assistant={assistant} />
    </AskDealTraceContext.Provider>
  )
}

interface PanelProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  assistant: ReturnType<typeof useAssistant>
}

function AskDealTracePanel({ open, onOpenChange, assistant }: PanelProps) {
  const { messages, busy, ask, regenerate, giveFeedback, clear } = assistant
  const session = useSession()
  const user = session.status === 'signed_in' ? session.user : null
  const questions = questionsFor(user?.roles ?? [])
  const firstName = user?.name.split(' ')[0] ?? ''
  const [draft, setDraft] = useState('')
  const scroller = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)
  const input = useRef<HTMLInputElement>(null)

  const last = [...messages].reverse().find((m) => m.role === 'assistant' && m.status === 'done')
  const lastSource = last?.role === 'assistant' ? last.source : undefined
  const lastModel = last?.role === 'assistant' ? last.model : undefined
  const ready = lastSource === 'live' || lastSource === 'cached'

  useEffect(() => {
    const el = scroller.current
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight
  }, [messages])

  function send(question: string) {
    if (busy || !question.trim()) return
    ask(question)
    stickToBottom.current = true
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    send(draft)
    setDraft('')
  }

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-full gap-0 sm:max-w-[480px]"
        onOpenAutoFocus={(e) => {
          e.preventDefault()
          input.current?.focus()
        }}
      >
        <SheetHeader className="gap-1 border-b pr-12">
          <div className="flex flex-wrap items-center gap-2">
            <SheetTitle className="flex items-center gap-1.5">
              <Sparkles className="size-4 text-brand" aria-hidden="true" />
              Ask DealTrace
            </SheetTitle>
            {messages.length > 0 && (
              <span className="inline-flex h-5 items-center gap-1.5 rounded-md border bg-card px-2 text-xs leading-4 text-text-muted" aria-live="polite">
                <span className={cn('size-1.5 rounded-full', ready ? 'bg-success' : 'bg-sev-medium')} aria-hidden="true" />
                {sourceLabel(lastSource, lastModel)}
              </span>
            )}
            {messages.length > 0 && (
              <Button variant="ghost" size="xs" className="ml-auto" disabled={busy} onClick={clear}>
                <MessageSquarePlus />
                New chat
              </Button>
            )}
          </div>
          <SheetDescription>
            Answers from the records you can see. It only reads: it cannot change deals, decide findings or contact customers.
          </SheetDescription>
        </SheetHeader>

        <div
          ref={scroller}
          onScroll={(e) => {
            const el = e.currentTarget
            stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
          }}
          className="flex-1 space-y-4 overflow-y-auto px-4 py-4"
        >
          {messages.length === 0 ? (
            <div className="space-y-3">
              <p className="text-[13px] leading-5 text-text">
                {firstName ? `Hi ${firstName}. ` : ''}Ask about your review queue, rooftops, deals, rules or the law. Every finding and deal in an answer links
                to its page.
              </p>
              <p className="text-xs leading-4 font-medium text-text-muted">Try one of these</p>
              <div className="flex flex-col items-start gap-1.5">
                {questions.map((q) => (
                  <Button key={q} variant="secondary" size="sm" className="h-auto py-1.5 text-left whitespace-normal" onClick={() => send(q)}>
                    {q}
                  </Button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m) =>
              m.role === 'user' ? (
                <div key={m.id} className="flex justify-end">
                  <p className="max-w-[85%] rounded-lg bg-brand-subtle px-3 py-2 text-[13px] leading-5 text-text">{m.text}</p>
                </div>
              ) : (
                <AssistantMessageView
                  key={m.id}
                  message={m}
                  dealId={null}
                  targets={NO_TARGETS}
                  onNavigate={() => onOpenChange(false)}
                  onRegenerate={() => regenerate(m.id)}
                  onFeedback={(v) => giveFeedback(m.id, v)}
                  onDecide={noop}
                />
              ),
            )
          )}
        </div>

        <div className="border-t bg-card px-4 py-3">
          {messages.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {questions.slice(0, 3).map((q) => (
                <Button key={q} variant="secondary" size="xs" disabled={busy} onClick={() => send(q)}>
                  {q}
                </Button>
              ))}
            </div>
          )}
          <form onSubmit={submit} className="flex items-center gap-2">
            <Input
              ref={input}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Ask about your queue, a deal or a rule"
              aria-label="Ask DealTrace a question"
              disabled={busy}
              maxLength={2000}
              className="h-8 text-[13px]"
            />
            <Button type="submit" size="icon-sm" aria-label="Send question" disabled={busy || draft.trim().length < 2}>
              <Send />
            </Button>
          </form>
        </div>
      </SheetContent>
    </Sheet>
  )
}

/** The top-bar button that opens Ask DealTrace on every page. */
export function AskDealTraceButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex h-8 shrink-0 items-center gap-1.5 rounded-md border border-chrome-border px-2.5 text-[13px] leading-[18px] font-medium text-white transition-colors outline-none hover:bg-white/10 focus-visible:ring-2 focus-visible:ring-accent-teal"
    >
      <Sparkles className="size-4 text-accent-teal" aria-hidden="true" />
      <span className="hidden sm:inline">Ask DealTrace</span>
      <span className="sr-only sm:hidden">Ask DealTrace</span>
    </button>
  )
}
