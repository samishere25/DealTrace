import { describe, expect, it } from 'vitest'

import { formatDateIn, linkWithLang, pickLang, smsHref, TEXT, whatsAppHref } from '@/features/customer/i18n'

describe('customer page languages', () => {
  it('has every English string in Spanish too, and the Spanish ones are not English', () => {
    expect(Object.keys(TEXT.es).sort()).toEqual(Object.keys(TEXT.en).sort())
    for (const key of Object.keys(TEXT.en) as (keyof typeof TEXT.en)[]) {
      const en = TEXT.en[key]
      const es = TEXT.es[key]
      if (typeof en === 'string' && typeof es === 'string') expect(es, key).not.toBe(en)
    }
    expect(TEXT.es.months(72)).toBe('72 meses')
  })

  it('takes ?lang= first, then the phone language, then English', () => {
    expect(pickLang('?lang=es', 'en-US')).toBe('es')
    expect(pickLang('?lang=en', 'es-MX')).toBe('en')
    expect(pickLang('', 'es-MX')).toBe('es')
    expect(pickLang('?lang=fr', undefined)).toBe('en')
  })

  it('dates follow the language', () => {
    expect(formatDateIn('en', '2026-11-19T12:00:00Z')).toBe('Nov 19, 2026')
    expect(formatDateIn('es', '2026-11-19T12:00:00Z')).toContain('2026')
    expect(formatDateIn('es', '2026-11-19T12:00:00Z')).toMatch(/nov/i)
  })
})

describe('sending the link', () => {
  const url = 'http://192.168.1.20:5173/t/abcdefghijklmnop'

  it('adds the language to the link only for Spanish', () => {
    expect(linkWithLang(url, 'en')).toBe(url)
    expect(linkWithLang(url, 'es')).toBe(`${url}?lang=es`)
    expect(linkWithLang(`${url}?x=1`, 'es')).toBe(`${url}?x=1&lang=es`)
  })

  it('builds an sms: and a WhatsApp link with the message and the link', () => {
    const sms = smsHref(url, 'es')
    expect(sms.startsWith('sms:?&body=')).toBe(true)
    const body = decodeURIComponent(sms.slice('sms:?&body='.length))
    expect(body).toContain('resumen de la compra')
    expect(body).toContain(`${url}?lang=es`)
    const wa = whatsAppHref(url, 'en')
    expect(wa.startsWith('https://wa.me/?text=')).toBe(true)
    expect(decodeURIComponent(wa.split('text=')[1] ?? '')).toContain(url)
  })
})
