import { useQuery } from '@tanstack/react-query'
import { ChevronRight, KeyRound, LoaderCircle } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router'
import { toast } from 'sonner'

import { RestoringSession } from '@/app/RequireAuth'
import { signIn, signInAsDemo, useSession } from '@/app/session'
import { APP_VERSION } from '@/app/version'
import { Wordmark } from '@/components/common/Wordmark'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { demoAccounts, type DemoAccount } from '@/lib/http'

const DEMO_EMAIL = 'compliance@harborline.example'

// What each demo role may do, so the person giving the demo can pick the right one.
const ROLE_HINT: Record<string, string> = {
  'Compliance Officer': 'Reviews and decides findings, all rooftops',
  'F&I Manager': 'Own rooftop only; cannot decide findings',
  'Internal Auditor': 'Read-only; verifies the audit log',
  'Legal Reviewer': 'Reviews rule drafts and law status',
  Administrator: 'Users, synthetic data and settings',
}

export function LoginPage() {
  const session = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from ?? '/'
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [demoPending, setDemoPending] = useState<string | null>(null)
  const accounts = useQuery({ queryKey: ['auth', 'demo-accounts'], queryFn: demoAccounts, staleTime: Infinity, retry: false })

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

  async function onDemo(account: DemoAccount) {
    if (pending) return
    setPending(true)
    setDemoPending(account.email)
    setError(null)
    try {
      const user = await signInAsDemo(account.email)
      toast.success(`Signed in as ${user.name}`)
      navigate(from, { replace: true })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign-in failed. Try again.')
    } finally {
      setPending(false)
      setDemoPending(null)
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

        {accounts.data && accounts.data.length > 0 && (
          <section aria-labelledby="demo-accounts" className="mt-5 border-t pt-4">
            <h2 id="demo-accounts" className="text-xs leading-4 font-medium text-text-muted">
              Demo accounts · one-click sign-in
            </h2>
            <ul className="mt-2 space-y-1">
              {accounts.data.map((a) => (
                <li key={a.email}>
                  <button
                    type="button"
                    disabled={pending}
                    onClick={() => void onDemo(a)}
                    title={a.rooftop ? `${a.name} works for ${a.rooftop} only` : undefined}
                    className="group flex w-full items-center gap-3 rounded-md border border-transparent px-2 py-1.5 text-left hover:border-border hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-60"
                  >
                    <span
                      aria-hidden="true"
                      className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-text group-hover:bg-card"
                    >
                      {a.initials}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm leading-5 font-medium text-text">
                        {a.name} <span className="font-normal text-text-muted">· {a.role}</span>
                      </span>
                      <span className="block truncate text-xs leading-4 text-text-muted">
                        {ROLE_HINT[a.role] ?? a.email}
                      </span>
                    </span>
                    {demoPending === a.email ? (
                      <LoaderCircle className="size-4 shrink-0 animate-spin text-text-muted" />
                    ) : (
                      <ChevronRight className="size-4 shrink-0 text-text-muted group-hover:text-text" />
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      <p className="flex items-center gap-2 text-xs leading-4 text-text-muted">
        <span className="size-1.5 rounded-full bg-success" aria-hidden="true" />
        DealTrace {APP_VERSION} · Synthetic demo data. The demo password is DEMO_PASSWORD in backend/.env.
      </p>
    </div>
  )
}
