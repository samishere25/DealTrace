import { useCallback } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'

import { queryClient } from '@/app/queryClient'
import { signOut } from '@/app/session'
import { clearReferenceCache } from '@/lib/api'

/** Ends the session on the server (the refresh cookie is revoked), clears cached data and returns to /login. */
export function useSignOut(): () => void {
  const navigate = useNavigate()
  return useCallback(() => {
    void signOut().finally(() => {
      navigate('/login', { replace: true })
      queryClient.clear()
      clearReferenceCache()
      toast.success('Signed out')
    })
  }, [navigate])
}
