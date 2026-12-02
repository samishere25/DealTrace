import { KeyRound, LoaderCircle } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router'
import { toast } from 'sonner'

import { RestoringSession } from '@/app/RequireAuth'
import { signIn, useSession } from '@/app/session'
import { APP_VERSION } from '@/app/version'
import { Wordmark } from '@/components/common/Wordmark'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

const DEMO_EMAIL = 'priya.shah@harborline.example'

export function LoginPage() {
  const session = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from ?? '/'
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (session.status === 'restoring') return <RestoringSession />
  if (session.status === 'signed_in' && !pending) return <Navigate to={from} replace />

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (pending) return
    const form = new FormData(e.currentTarget)
    const email = String(form.get('email') ?? '')
    const password = String(form.get('password') ?? '')
    if (!email || !password) {
      setError('Enter your email and password.')
      return
    }
    setPending(true)
    setError(null)
    try {
      const user = await signIn(email, password)
      toast.success(`Signed in as ${user.name}`)
      navigate(from, { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign-in failed. Try again.')
    } finally {
      setPending(false)
    }
  }

  function onSso() {
    toast.info('Single sign-on is not set up for this workspace. Sign in with your email and password.')
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-6 bg-app px-4 py-10">
      <div className="w-full max-w-[380px] rounded-lg border bg-card p-6">
        <div className="flex justify-center">
          <Wordmark />
        </div>
        <div className="mt-5 text-center">
          <h1 className="text-xl leading-7 font-semibold tracking-tight text-text">Sign in</h1>
          <p className="mt-0.5 text-sm leading-5 text-text-muted">Harborline Auto Group compliance workspace</p>
        </div>

        <form onSubmit={onSubmit} className="mt-5 space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" name="email" autoComplete="username" defaultValue={DEMO_EMAIL} required />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="password">Password</Label>
            <Input
              id="password"
              type="password"
              name="password"
              autoComplete="current-password"
              required
              aria-describedby={error ? 'login-error' : undefined}
            />
          </div>
          {error && (
            <p id="login-error" role="alert" className="text-xs leading-4 text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" className="w-full" disabled={pending}>
            {pending && <LoaderCircle className="animate-spin" />}
            {pending ? 'Signing in' : 'Sign in'}
          </Button>
        </form>

        <div className="my-4 flex items-center gap-3 text-xs leading-4 text-text-muted" role="presentation">
          <span className="h-px flex-1 bg-border" />
          or
          <span className="h-px flex-1 bg-border" />
        </div>

        <Button type="button" variant="secondary" className="w-full" disabled={pending} onClick={onSso}>
          <KeyRound />
          Sign in with SSO
        </Button>
      </div>

      <p className="flex items-center gap-2 text-xs leading-4 text-text-muted">
        <span className="size-1.5 rounded-full bg-success" aria-hidden="true" />
        DealTrace {APP_VERSION} · Synthetic demo data. The demo password is DEMO_PASSWORD in backend/.env.
      </p>
    </div>
  )
}
