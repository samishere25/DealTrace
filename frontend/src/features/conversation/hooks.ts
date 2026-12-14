import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { api } from '@/lib/api'

/** Every conversation already checked against one deal. */
export function useConversations(dealId: string | null) {
  return useQuery({
    queryKey: ['conversations', 'list', dealId],
    queryFn: () => api.listConversations(dealId as string),
    enabled: dealId !== null && dealId !== '',
  })
}

export function useConversation(recordingId: string | null) {
  return useQuery({
    queryKey: ['conversations', 'detail', recordingId],
    queryFn: () => api.getConversation(recordingId as string),
    enabled: recordingId !== null,
  })
}

/** Checks a pasted transcript, or an audio file that is transcribed first. */
export function useCheckConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ dealId, transcript, file, consent }: { dealId: string; transcript?: string; file?: File; consent: boolean }) =>
      file ? api.checkConversationAudio(dealId, file, consent) : api.checkConversation(dealId, transcript ?? '', consent),
    onSuccess: (result) => {
      const bad = result.contradicted
      if (bad > 0) toast.warning(`${bad} statement${bad === 1 ? '' : 's'} the deal record disagrees with`)
      else toast.success('Nothing in this conversation contradicts the deal record')
      for (const key of [['conversations'], ['audit'], ['activity']]) void queryClient.invalidateQueries({ queryKey: key })
    },
    onError: (error) => {
      toast.error(error instanceof Error ? error.message : 'Could not check the conversation. Try again.')
    },
  })
}
