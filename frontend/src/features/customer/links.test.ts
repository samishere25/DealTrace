import { describe, expect, it } from 'vitest'

import { onThisComputer, phoneBaseUrl } from '@/features/customer/links'

const local = { protocol: 'http:', hostname: 'localhost', port: '5173', origin: 'http://localhost:5173' }

describe('phoneBaseUrl', () => {
  it('swaps localhost for the Wi-Fi address', () => {
    expect(phoneBaseUrl(local, '192.168.1.17')).toBe('http://192.168.1.17:5173')
  })
  it('leaves it to the API when the address is not known', () => {
    expect(phoneBaseUrl(local, '')).toBeUndefined()
    expect(phoneBaseUrl(local, undefined)).toBeUndefined()
  })
  it('keeps a network address the app was opened on', () => {
    const lan = { protocol: 'http:', hostname: '192.168.1.17', port: '5173', origin: 'http://192.168.1.17:5173' }
    expect(phoneBaseUrl(lan, '10.0.0.4')).toBe('http://192.168.1.17:5173')
  })
})

describe('onThisComputer', () => {
  it('opens the same page and language on this computer', () => {
    expect(onThisComputer('http://192.168.1.2:5173/t/abc?lang=es', 'http://localhost:5173')).toBe('http://localhost:5173/t/abc?lang=es')
  })
})
