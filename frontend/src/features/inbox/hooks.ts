import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { toast } from 'sonner'

import { api, type VersionDecision } from '@/lib/api'
import type { WatchlistPatch } from '@/types/api.gen'

export const INBOX_KEY = ['inbox'] as const

/**
 * The inbox, kept fresh by the server's feed: any event (a new draft, suggestion or watchlist item) refetches it.
 * `enabled` is false for a role that cannot review, so nothing is requested.
 */
export function useInbox(enabled = true) {
  const queryClient = useQueryClient()
  useEffect(() => {
    if (!enabled) return
    const ctrl = new AbortController()
    void api
      .followInbox(() => void queryClient.invalidateQueries({ queryKey: INBOX_KEY }), ctrl.signal)
      .catch(() => undefined) // the list still works without the live feed; Retry refetches it
    return () => ctrl.abort()
  }, [queryClient, enabled])
  return useQuery({ queryKey: [...INBOX_KEY, 'items'], queryFn: () => api.regulatoryInbox(), enabled })
}

/** The details the inbox rows show for suggestions, retirements and watchlist items. */
export function useInboxDetails(enabled = true) {
  const suggestions = useQuery({ queryKey: [...INBOX_KEY, 'suggestions'], queryFn: () => api.thresholdSuggestions(), enabled })
  const retirements = useQuery({ queryKey: [...INBOX_KEY, 'retirements'], queryFn: () => api.retirements(), enabled })
  const watchlist = useQuery({ queryKey: [...INBOX_KEY, 'watchlist'], queryFn: () => api.watchlist(), enabled })
  return { suggestions, retirements, watchlist }
}

export function useRuleVersion(id: string) {
  return useQuery({ queryKey: [...INBOX_KEY, 'version', id], queryFn: () => api.getRuleVersion(id) })
}

function useRefresh() {
  const queryClient = useQueryClient()
  return () => {
    for (const key of [INBOX_KEY, ['rules'], ['audit'], ['activity'], ['notifications']]) void queryClient.invalidateQueries({ queryKey: key })
  }
}

const VERSION_DONE: Record<VersionDecision, string> = { approve: 'approved', request_changes: 'sent back for changes', reject: 'rejected' }

export function useDecideVersion() {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: ({ id, decision, comment }: { id: string; decision: VersionDecision; comment: string }) => api.decideRuleVersion(id, decision, comment),
    onSuccess: (v, { decision }) => {
      toast.success(`${v.rule_key} v${v.version_no} ${VERSION_DONE[decision]}`)
      if (v.activation_error) toast.warning(v.activation_error)
      refresh()
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not record the decision. Try again.'),
  })
}

export function useDecideItem() {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: async (input: { kind: 'threshold_suggestion' | 'retirement_proposal'; id: string; accept: boolean; comment: string } | { kind: 'watchlist_item'; id: string; status: WatchlistPatch['status'] }) => {
      if (input.kind === 'watchlist_item') await api.decideWatchlist(input.id, input.status)
      else if (input.kind === 'threshold_suggestion') await api.decideSuggestion(input.id, input.accept, input.comment)
      else await api.decideRetirement(input.id, input.accept, input.comment)
      return input
    },
    onSuccess: (input) => {
      const what = input.kind === 'watchlist_item' ? `Watchlist item ${input.status}` : `${input.kind === 'threshold_suggestion' ? 'Suggestion' : 'Retirement'} ${input.accept ? 'accepted' : 'rejected'}`
      toast.success(`${what} · Audit event recorded`)
      refresh()
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not record the decision. Try again.'),
  })
}
