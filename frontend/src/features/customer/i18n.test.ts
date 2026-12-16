import { describe, expect, it } from 'vitest'

import { formatDateIn, LANGS, linkWithLang, pickLang, smsHref, TEXT, whatsAppHref } from '@/features/customer/i18n'

describe('customer page languages', () => {
  it('has every English string in every language, and none of them is left in English', () => {
    expect(Object.keys(TEXT).sort()).toEqual(LANGS.map((l) => l.value).sort())
    for (const { value: lang } of LANGS) {
      if (lang === 'en') continue
      expect(Object.keys(TEXT[lang]).sort(), lang).toEqual(Object.keys(TEXT.en).sort())
      for (const key of Object.keys(TEXT.en) as (keyof typeof TEXT.en)[]) {
        const en = TEXT.en[key]
        const other = TEXT[lang][key]
        if (typeof en === 'string' && typeof other === 'string') expect(other, `${lang}.${key}`).not.toBe(en)
      }
      expect(TEXT[lang].months(72), lang).toContain('72')
    }
    expect(TEXT.es.months(72)).toBe('72 meses')
    expect(TEXT.hi.months(72)).toBe('72 महीने')
  })

  it('takes ?lang= first, then the phone language, then English', () => {
    expect(pickLang('?lang=es', 'en-US')).toBe('es')
    expect(pickLang('?lang=en', 'es-MX')).toBe('en')
    expect(pickLang('?lang=hi', 'en-US')).toBe('hi')
    expect(pickLang('', 'es-MX')).toBe('es')
    expect(pickLang('', 'zh-CN')).toBe('zh')
    expect(pickLang('', 'pa-IN')).toBe('pa')
    expect(pickLang('', 'fil-PH')).toBe('tl')
    expect(pickLang('?lang=fr', undefined)).toBe('en')
    expect(pickLang('', 'fr-FR')).toBe('en')
  })

  it('dates follow the language', () => {
    expect(formatDateIn('en', '2026-11-19T12:00:00Z')).toBe('Nov 19, 2026')
    expect(formatDateIn('es', '2026-11-19T12:00:00Z')).toContain('2026')
    expect(formatDateIn('es', '2026-11-19T12:00:00Z')).toMatch(/nov/i)
    expect(formatDateIn('ko', '2026-11-19T12:00:00Z')).toContain('2026')
    expect(formatDateIn('pa', '2027-01-15T12:00:00Z')).toBe('15 ਜਨਵਰੀ 2027')
    expect(formatDateIn('pa', '2026-12-01T05:00:00Z')).toBe('30 ਨਵੰਬਰ 2026') // still Nov 30 in California
  })
})

describe('sending the link', () => {
  const url = 'http://192.168.1.20:5173/t/abcdefghijklmnop'

  it('adds the language to the link for every language but English', () => {
    expect(linkWithLang(url, 'en')).toBe(url)
    expect(linkWithLang(url, 'es')).toBe(`${url}?lang=es`)
    expect(linkWithLang(`${url}?x=1`, 'es')).toBe(`${url}?x=1&lang=es`)
    expect(linkWithLang(url, 'hi')).toBe(`${url}?lang=hi`)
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
    for (const { value: lang } of LANGS) {
      const text = decodeURIComponent(smsHref(url, lang).slice('sms:?&body='.length))
      expect(text, lang).toContain(linkWithLang(url, lang))
    }
  })
})
