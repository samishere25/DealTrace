import { useCallback, useEffect, useReducer, useRef } from 'react'

import type { AnswerSource, AssistantEvent } from '@/features/agent/stream'
import { api } from '@/lib/api'

export interface Step {
  name: string
  label: string
  done: boolean
}

export interface AssistantMessage {
  id: string
  role: 'assistant'
  kind: 'summary' | 'followup'
  /** The question asked; null for the case summary. Kept so Regenerate can ask again. */
  question: string | null
  steps: Step[]
  text: string
  status: 'streaming' | 'done' | 'error'
  error?: string
  latency_ms?: number
  tools_used: string[]
  model?: string | null
  source?: AnswerSource
  feedback: 'up' | 'down' | null
}

export interface UserMessage {
  id: string
  role: 'user'
  text: string
}

export type Message = UserMessage | AssistantMessage

type Action =
  | { type: 'clear' }
  | { type: 'add'; message: Message }
  | { type: 'reset'; id: string }
  | { type: 'event'; id: string; event: AssistantEvent }
  | { type: 'finish'; id: string }
  | { type: 'fail'; id: string; error: string }
  | { type: 'feedback'; id: string; value: 'up' | 'down' }

export function newAssistant(id: string, kind: AssistantMessage['kind'], question: string | null): AssistantMessage {
  return { id, role: 'assistant', kind, question, steps: [], text: '', status: 'streaming', tools_used: [], feedback: null }
}

function applyEvent(m: AssistantMessage, event: AssistantEvent): AssistantMessage {
  const finished = m.steps.map((s) => ({ ...s, done: true }))
  switch (event.type) {
    case 'tool':
      return { ...m, steps: [...finished, { name: event.name, label: event.label, done: false }] }
    case 'token':
      return { ...m, steps: finished, text: m.text + event.text }
    case 'done':
      return {
        ...m,
        steps: finished,
        status: 'done',
        latency_ms: event.latency_ms,
        tools_used: event.tools_used,
        model: event.model,
        source: event.source,
      }
    case 'saved':
      return m
  }
}

export function reducer(state: Message[], action: Action): Message[] {
  const update = (id: string, f: (m: AssistantMessage) => AssistantMessage) =>
    state.map((m) => (m.id === id && m.role === 'assistant' ? f(m) : m))
  switch (action.type) {
    case 'clear':
      return []
    case 'add':
      return [...state, action.message]
    case 'reset':
      return update(action.id, (m) => newAssistant(m.id, m.kind, m.question))
    case 'event':
      return update(action.id, (m) => applyEvent(m, action.event))
    case 'finish':
      return update(action.id, (m) => (m.status === 'streaming' ? { ...m, status: 'done', steps: m.steps.map((s) => ({ ...s, done: true })) } : m))
    case 'fail':
      return update(action.id, (m) => ({ ...m, status: 'error', error: action.error, steps: m.steps.map((s) => ({ ...s, done: true })) }))
    case 'feedback':
      return update(action.id, (m) => ({ ...m, feedback: action.value }))
  }
}

/**
 * The review assistant for one deal: the case summary streams when the panel opens, follow-up questions continue the
 * same saved thread, and every answer streams from the backend (tool steps, text, then done).
 *
 * With a null deal id it is Ask DealTrace, the group assistant: no case summary, only the questions the user asks.
 */
export function useAssistant(dealId: string | null) {
  const [messages, dispatch] = useReducer(reducer, [])
  const controllers = useRef(new Map<string, AbortController>())
  const thread = useRef<string | null>(null)
  const counter = useRef(0)

  const run = useCallback(
    async (id: string, question: string | null) => {
      controllers.current.get(id)?.abort()
      const ctrl = new AbortController()
      controllers.current.set(id, ctrl)
      try {
        await api.streamAssistant(
          dealId,
          question,
          thread.current,
          (event) => {
            if (event.type === 'saved') thread.current = event.thread_id || thread.current
            else dispatch({ type: 'event', id, event })
          },
          ctrl.signal,
        )
        if (!ctrl.signal.aborted) dispatch({ type: 'finish', id })
      } catch (e) {
        if (!ctrl.signal.aborted) dispatch({ type: 'fail', id, error: e instanceof Error ? e.message : 'The assistant could not answer. Try again.' })
      }
    },
    [dealId],
  )

  useEffect(() => {
    thread.current = null
    dispatch({ type: 'clear' })
    if (dealId !== null) {
      dispatch({ type: 'add', message: newAssistant('summary', 'summary', null) })
      void run('summary', null)
    }
    const live = controllers.current
    return () => {
      live.forEach((c) => c.abort())
      live.clear()
    }
  }, [dealId, run])

  const ask = useCallback(
    (question: string) => {
      const text = question.trim()
      if (!text) return
      const id = `q${++counter.current}`
      dispatch({ type: 'add', message: { id: `${id}-user`, role: 'user', text } })
      dispatch({ type: 'add', message: newAssistant(id, 'followup', text) })
      void run(id, text)
    },
    [run],
  )

  const regenerate = useCallback(
    (id: string) => {
      const m = messages.find((x) => x.id === id)
      if (!m || m.role !== 'assistant') return
      dispatch({ type: 'reset', id })
      void run(id, m.question)
    },
    [messages, run],
  )

  const giveFeedback = useCallback((id: string, value: 'up' | 'down') => dispatch({ type: 'feedback', id, value }), [])

  const clear = useCallback(() => {
    controllers.current.forEach((c) => c.abort())
    controllers.current.clear()
    thread.current = null
    dispatch({ type: 'clear' })
  }, [])

  const busy = messages.some((m) => m.role === 'assistant' && m.status === 'streaming')
  return { messages, busy, ask, regenerate, giveFeedback, clear }
}
