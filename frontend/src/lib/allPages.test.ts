import { describe, expect, it } from 'vitest'

import { allPages, MAX_PAGE_SIZE } from '@/lib/allPages'

function list(total: number) {
  const rows = Array.from({ length: total }, (_, i) => i)
  const asked: number[] = []
  const fetchPage = (page: number, pageSize: number) => {
    asked.push(pageSize)
    const items = rows.slice((page - 1) * pageSize, page * pageSize)
    return Promise.resolve({ items, total, page, page_size: pageSize })
  }
  return { fetchPage, asked }
}

describe('allPages', () => {
  it('fetches every page at the largest page size the API allows', async () => {
    const { fetchPage, asked } = list(431)
    const r = await allPages(fetchPage)
    expect(r.items).toHaveLength(431)
    expect(r.items.at(-1)).toBe(430)
    expect(asked).toEqual([MAX_PAGE_SIZE, MAX_PAGE_SIZE, MAX_PAGE_SIZE])
    expect(r.truncated).toBe(false)
  })
  it('handles an empty list and an exact multiple of the page size', async () => {
    expect((await allPages(list(0).fetchPage)).items).toEqual([])
    expect((await allPages(list(400).fetchPage)).items).toHaveLength(400)
  })
  it('stops at the row limit and says so', async () => {
    const r = await allPages(list(1000).fetchPage, 300)
    expect(r.items).toHaveLength(300)
    expect(r.truncated).toBe(true)
  })
})
