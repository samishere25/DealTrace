import type { Paginated } from '@/types'

/** The API returns at most this many rows per page (page_size le=200). */
export const MAX_PAGE_SIZE = 200

/**
 * Every row of a paginated list, fetched page by page at the API's largest page size, for exports. Stops at
 * `maxRows` so a runaway list cannot hang the browser; `truncated` says when that happened.
 */
export async function allPages<T>(
  fetchPage: (page: number, pageSize: number) => Promise<Paginated<T>>,
  maxRows = 20000,
): Promise<{ items: T[]; total: number; truncated: boolean }> {
  const items: T[] = []
  let total = 0
  for (let page = 1; items.length < maxRows; page++) {
    const res = await fetchPage(page, MAX_PAGE_SIZE)
    total = res.total
    items.push(...res.items)
    if (res.items.length < MAX_PAGE_SIZE || items.length >= total) break
  }
  return { items: items.slice(0, maxRows), total, truncated: total > maxRows }
}
