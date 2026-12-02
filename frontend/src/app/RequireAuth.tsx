import { LoaderCircle } from 'lucide-react'
import { Navigate, useLocation } from 'react-router'

import { AppShell } from '@/app/AppShell'
import { useSession } from '@/app/session'

/** Signed-out visitors go to /login (and come back afterwards). Signed-in users get the shell with the page inside it. */
export function RequireAuth() {
  const session = useSession()
  const location = useLocation()
  if (session.status === 'restoring') return <RestoringSession />
  if (session.status === 'signed_out') {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />
  }
  return <AppShell />
}

export function RestoringSession() {
  return (
    <div className="flex min-h-screen items-center justify-center gap-2 bg-app text-sm text-text-muted" role="status">
      <LoaderCircle className="size-4 animate-spin" aria-hidden="true" />
      Restoring your session
    </div>
  )
}
