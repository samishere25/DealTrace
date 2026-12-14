import { createContext, useContext } from 'react'

export interface AskDealTraceApi {
  open: boolean
  setOpen: (open: boolean) => void
  /** Opens the panel and asks the question. */
  askNow: (question: string) => void
}

export const AskDealTraceContext = createContext<AskDealTraceApi | null>(null)

/** Ask DealTrace, the group assistant: one panel for the whole app (AppShell provides it). */
export function useAskDealTrace(): AskDealTraceApi {
  const api = useContext(AskDealTraceContext)
  if (api === null) throw new Error('useAskDealTrace needs AskDealTraceProvider (AppShell)')
  return api
}
