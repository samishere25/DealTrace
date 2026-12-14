import { useMutation, useQuery } from '@tanstack/react-query'

import { api } from '@/lib/api'
import type { TimeMachineInput } from '@/types'

/** The slider's range and the dates on which the rulebook changes. */
export function useRulebookTimeline() {
  return useQuery({ queryKey: ['time-machine', 'timeline'], queryFn: () => api.rulebookTimeline() })
}

/**
 * One replay. A mutation rather than a query: it runs when the reviewer asks, and nothing it does is cached as
 * the truth about a deal. The API writes nothing, so re-running is always safe.
 */
export function useRulebookReplay() {
  return useMutation({ mutationFn: (input: TimeMachineInput) => api.replayRulebook(input) })
}
