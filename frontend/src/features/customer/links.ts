interface Where {
  protocol: string
  hostname: string
  port: string
  origin: string
}

const LOCAL = new Set(['localhost', '127.0.0.1', '[::1]'])

/**
 * Where a phone reaches this web app, for the customer QR code. Opened as localhost, that is this computer's Wi-Fi
 * address (known when the dev server runs with --host); opened by network address, it is that address. Undefined
 * leaves the choice to the API (PUBLIC_BASE_URL).
 */
export function phoneBaseUrl(where: Where, lanIp: string | undefined): string | undefined {
  if (!LOCAL.has(where.hostname)) return where.origin
  if (!lanIp) return undefined
  return `${where.protocol}//${lanIp}${where.port ? `:${where.port}` : ''}`
}

/** The same customer page on this computer, whatever address the QR code uses. */
export function onThisComputer(url: string, origin: string): string {
  const u = new URL(url)
  return `${origin}${u.pathname}${u.search}`
}
