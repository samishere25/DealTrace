import { QueryClient } from '@tanstack/react-query'

/**
 * No automatic retries: a failed request shows its error state with a Retry button,
 * and the error state with its Retry button should be what people see.
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 30_000, refetchOnWindowFocus: false },
  },
})
