/**
 * HTTP transport to the DealTrace API (/api/v1, proxied by Vite in development).
 * The access token lives in memory only; the refresh token is an httpOnly cookie the browser sends to /auth.
 * A 401 triggers one refresh and one retry. Errors keep the API's {error: {code, message}} as ApiError.
 */
import type { User } from '@/types'

export type ApiErrorCode =
  | 'NOT_FOUND'
  | 'VALIDATION'
  | 'CONFLICT'
  | 'UNAUTHENTICATED'
  | 'FORBIDDEN'
  | 'NETWORK'
  | 'SERVER'

export class ApiError extends Error {
  readonly code: ApiErrorCode
  readonly status: number

  constructor({ code, message, status = 0 }: { code: ApiErrorCode; message: string; status?: number }) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
  }
}

const BASE = `${(import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''}/api/v1`

let accessToken: string | null = null
let refreshing: Promise<boolean> | null = null
const listeners = new Set<() => void>()

export interface TokenOut {
  access_token: string
  expires_in: number
  expires_at: string
  user: User & { roles: string[] }
}

export function setAccessToken(token: string | null): void {
  accessToken = token
  for (const l of listeners) l()
}

export function hasAccessToken(): boolean {
  return accessToken !== null
}

export function onTokenChange(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function codeFor(status: number, apiCode: string | undefined): ApiErrorCode {
  if (status === 401) return 'UNAUTHENTICATED'
  if (status === 403) return 'FORBIDDEN'
  if (status === 404) return 'NOT_FOUND'
  if (status === 409 || apiCode === 'INVALID_TRANSITION' || apiCode === 'CONFLICT') return 'CONFLICT'
  if (status === 400 || status === 422) return 'VALIDATION'
  return 'SERVER'
}

async function toError(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status}).`
  let apiCode: string | undefined
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string } }
    if (body.error?.message) message = body.error.message
    apiCode = body.error?.code
  } catch {
    // not JSON
  }
  return new ApiError({ code: codeFor(res.status, apiCode), message, status: res.status })
}

/** Uses the refresh cookie for a new access token. Concurrent callers share one refresh. */
export function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const res = await fetch(`${BASE}/auth/refresh`, { method: 'POST', credentials: 'include' })
      if (!res.ok) {
        setAccessToken(null)
        return false
      }
      const token = (await res.json()) as TokenOut
      setAccessToken(token.access_token)
      return true
    } catch {
      return false
    } finally {
      refreshing = null
    }
  })()
  return refreshing
}

export type Query = Record<string, string | number | boolean | readonly (string | number)[] | null | undefined>

export function withQuery(path: string, query?: Query): string {
  if (!query) return path
  const params = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v)) for (const item of v) params.append(k, String(item))
    else params.append(k, String(v))
  }
  const qs = params.toString()
  return qs ? `${path}?${qs}` : path
}

async function send(method: string, path: string, body: unknown, retry: boolean, signal?: AbortSignal): Promise<Response> {
  const headers: Record<string, string> = {}
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`
  // FormData sets its own Content-Type, boundary and all; setting it here would break the upload.
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(`${BASE}${path}`, {
      method,
      headers,
      credentials: 'include',
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      signal,
    })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ApiError({ code: 'NETWORK', message: 'Cannot reach the DealTrace API. Check that the backend is running.' })
  }
  if (res.status === 401 && retry && (await refreshSession())) return send(method, path, body, false, signal)
  if (!res.ok) throw await toError(res)
  return res
}

export async function http<T>(method: 'GET' | 'POST' | 'PATCH' | 'DELETE', path: string, body?: unknown): Promise<T> {
  const res = await send(method, path, body, true)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export const get = <T>(path: string, query?: Query) => http<T>('GET', withQuery(path, query))
export const post = <T>(path: string, body?: unknown) => http<T>('POST', path, body ?? {})
export const patch = <T>(path: string, body: unknown) => http<T>('PATCH', path, body)
export const del = (path: string) => http<void>('DELETE', path)
/** A multipart upload (the F&I conversation checker's audio), with the same sign-in and refresh. */
export const postForm = <T>(path: string, form: FormData) => http<T>('POST', path, form)

/** A file download (for example an evidence pack ZIP), with the same sign-in and refresh as every other call. */
export async function getBlob(path: string): Promise<Blob> {
  const res = await send('GET', path, undefined, true)
  return res.blob()
}

/**
 * Server-sent events from a POST (the assistant): calls onEvent for every event until the stream ends.
 * Aborting the signal stops reading; the promise then resolves quietly.
 */
export function postStream(
  path: string,
  body: unknown,
  onEvent: (event: string, data: unknown) => void,
  signal?: AbortSignal,
): Promise<void> {
  return readStream('POST', path, body, onEvent, signal)
}

/** Server-sent events from a GET (the regulatory inbox feed). Comment lines (heartbeats) are skipped. */
export function getStream(path: string, onEvent: (event: string, data: unknown) => void, signal?: AbortSignal): Promise<void> {
  return readStream('GET', path, undefined, onEvent, signal)
}

async function readStream(
  method: 'GET' | 'POST',
  path: string,
  body: unknown,
  onEvent: (event: string, data: unknown) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response
  try {
    res = await send(method, path, body, true, signal)
  } catch (e) {
    if (signal?.aborted) return
    throw e
  }
  const reader = res.body?.getReader()
  if (!reader) return
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    let chunk: ReadableStreamReadResult<Uint8Array>
    try {
      chunk = await reader.read()
    } catch (e) {
      if (signal?.aborted) return
      throw new ApiError({ code: 'NETWORK', message: e instanceof Error ? e.message : 'The stream was interrupted.' })
    }
    const { value, done } = chunk
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let cut = buffer.indexOf('\n\n')
    while (cut >= 0) {
      const block = buffer.slice(0, cut)
      buffer = buffer.slice(cut + 2)
      let event = 'message'
      let data = ''
      for (const line of block.split('\n')) {
        if (line.startsWith('event: ')) event = line.slice(7)
        else if (line.startsWith('data: ')) data += line.slice(6)
      }
      if (data) onEvent(event, JSON.parse(data))
      cut = buffer.indexOf('\n\n')
    }
  }
}

async function signInWith(path: string, body: Record<string, string>): Promise<TokenOut> {
  const res = await fetch(`${BASE}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }).catch(() => {
    throw new ApiError({ code: 'NETWORK', message: 'Cannot reach the DealTrace API. Check that the backend is running.' })
  })
  if (!res.ok) throw await toError(res)
  const token = (await res.json()) as TokenOut
  setAccessToken(token.access_token)
  return token
}

export function login(email: string, password: string): Promise<TokenOut> {
  return signInWith('/auth/login', { email, password })
}

/** One-click sign-in as a seeded demo user (no password); the API allows it only while DEMO_QUICK_LOGIN is on. */
export function demoLogin(email: string): Promise<TokenOut> {
  return signInWith('/auth/demo-login', { email })
}

export interface DemoAccount {
  email: string
  name: string
  role: string
  rooftop: string | null
  initials: string
}

/** The demo users offered for one-click sign-in; empty when it is turned off or the API cannot be reached. */
export async function demoAccounts(): Promise<DemoAccount[]> {
  try {
    const res = await fetch(`${BASE}/auth/demo-accounts`, { credentials: 'include' })
    return res.ok ? ((await res.json()) as DemoAccount[]) : []
  } catch {
    return []
  }
}

export async function logout(): Promise<void> {
  try {
    await fetch(`${BASE}/auth/logout`, { method: 'POST', credentials: 'include' })
  } finally {
    setAccessToken(null)
  }
}
