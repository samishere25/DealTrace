import { useSyncExternalStore } from 'react'

import { demoLogin, get, hasAccessToken, login, logout, onTokenChange, refreshSession } from '@/lib/http'
import type { User } from '@/types'

/**
 * The signed-in session. The access token lives in memory only (src/lib/http.ts); the refresh token is an httpOnly
 * cookie, so a reload restores the session through POST /auth/refresh and GET /me. Nothing is kept in localStorage.
 */
export type SessionUser = User & { roles: string[] }

export type SessionState =
  | { status: 'restoring' }
  | { status: 'signed_out' }
  | { status: 'signed_in'; user: SessionUser; signed_in_at: string }

let state: SessionState = { status: 'restoring' }
let restoring: Promise<void> | null = null
const listeners = new Set<() => void>()

function set(next: SessionState): void {
  state = next
  for (const l of listeners) l()
}

export function getSession(): SessionState {
  return state
}

/** On load: use the refresh cookie, if there is one, for a token and the user. */
export function restoreSession(): Promise<void> {
  restoring ??= (async () => {
    try {
      if (await refreshSession()) {
        const user = await get<SessionUser>('/me')
        set({ status: 'signed_in', user, signed_in_at: new Date().toISOString() })
        return
      }
    } catch {
      // fall through to signed out
    }
    set({ status: 'signed_out' })
  })().finally(() => {
    restoring = null
  })
  return restoring
}

export async function signIn(email: string, password: string): Promise<SessionUser> {
  const token = await login(email.trim(), password)
  set({ status: 'signed_in', user: token.user, signed_in_at: new Date().toISOString() })
  return token.user
}

/** One-click sign-in as a seeded demo user, from the login page. */
export async function signInAsDemo(email: string): Promise<SessionUser> {
  const token = await demoLogin(email)
  set({ status: 'signed_in', user: token.user, signed_in_at: new Date().toISOString() })
  return token.user
}

export async function signOut(): Promise<void> {
  try {
    await logout()
  } finally {
    set({ status: 'signed_out' })
  }
}

// A refresh that fails mid-session (the cookie expired or was revoked) signs the user out.
onTokenChange(() => {
  if (state.status === 'signed_in' && !hasAccessToken()) set({ status: 'signed_out' })
})

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useSession(): SessionState {
  return useSyncExternalStore(subscribe, getSession, getSession)
}

/** Whether a signed-in session holds the role. The API still checks every action; this only shapes the screen. */
export function hasRole(session: SessionState, role: string): boolean {
  return session.status === 'signed_in' && session.user.roles.includes(role)
}

export function useHasRole(role: string): boolean {
  return hasRole(useSession(), role)
}
