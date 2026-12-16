import { useQuery } from '@tanstack/react-query'
import { CalendarClock, Car, ChevronDown, CircleAlert, Globe, Info, Phone, RotateCw } from 'lucide-react'
import { useEffect } from 'react'
import { useParams, useSearchParams } from 'react-router'

import { Wordmark } from '@/components/common/Wordmark'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { formatDateIn, LANGS, pickLang, TEXT, type Lang } from '@/features/customer/i18n'
import { ApiError, api } from '@/lib/api'
import { formatMoney } from '@/lib/format'

function Row({ label, value, strong = false }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-[15px] text-text-muted">{label}</dt>
      <dd className={strong ? 'text-lg font-semibold tabular-nums text-text' : 'text-[15px] tabular-nums text-text'}>{value}</dd>
    </div>
  )
}

/** A native select: on a phone it opens the phone's own picker, which is easiest to use with a thumb. */
function LangSelect({ lang, onChange, label }: { lang: Lang; onChange: (l: Lang) => void; label: string }) {
  return (
    <label className="relative flex items-center rounded-md border bg-card text-sm focus-within:ring-2 focus-within:ring-brand">
      <Globe className="pointer-events-none absolute left-2 size-4 text-text-muted" aria-hidden="true" />
      <span className="sr-only">{label}</span>
      <select
        value={lang}
        onChange={(e) => onChange(e.target.value as Lang)}
        className="h-9 appearance-none bg-transparent py-1 pr-7 pl-8 font-medium text-text outline-none"
      >
        {LANGS.map((l) => (
          <option key={l.value} value={l.value} lang={l.value}>
            {l.label}
          </option>
        ))}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 size-4 text-text-muted" aria-hidden="true" />
    </label>
  )
}

/** /t/:token: the customer's own page, no sign-in. Plain words in the buyer's language, large type, one column for a phone. */
export function CustomerPage() {
  const { token = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const lang = pickLang(`?${params.toString()}`, typeof navigator === 'undefined' ? undefined : navigator.language)
  const t = TEXT[lang]
  const q = useQuery({ queryKey: ['public', 'customer', token, lang], queryFn: () => api.customerSummary(token, lang), retry: false })
  const money = (v: number | null): string => (v === null ? t.notSet : formatMoney(v))

  const setLang = (l: Lang) => {
    const next = new URLSearchParams(params)
    next.set('lang', l)
    setParams(next, { replace: true })
  }

  useEffect(() => {
    document.title = t.title
    document.documentElement.lang = lang
  }, [t.title, lang])

  return (
    <main className="mx-auto min-h-dvh max-w-md bg-background px-4 py-6 text-text" lang={lang}>
      <header className="mb-5 flex items-center justify-between gap-3">
        <Wordmark />
        <LangSelect lang={lang} onChange={setLang} label={t.language} />
      </header>

      {q.isPending ? (
        <div className="space-y-4" role="status" aria-label={t.loading}>
          <Skeleton className="h-7 w-3/4" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : q.isError ? (
        <div role="alert" className="mt-10 flex flex-col items-center gap-3 text-center">
          <CircleAlert className="size-8 text-sev-high" aria-hidden="true" />
          <p className="text-[15px] leading-6">{q.error instanceof ApiError && q.error.code === 'NOT_FOUND' ? t.gone : t.failed}</p>
          {!(q.error instanceof ApiError && q.error.code === 'NOT_FOUND') && (
            <Button variant="secondary" onClick={() => void q.refetch()}>
              <RotateCw />
              {t.retry}
            </Button>
          )}
        </div>
      ) : (
        <div className="space-y-5">
          <section>
            <p className="flex items-center gap-2 text-sm text-text-muted">
              <Car className="size-4" aria-hidden="true" />
              {q.data.prepared_for ? t.preparedFor(q.data.prepared_for) : t.yourVehicle} · {q.data.deal_reference}
            </p>
            <h1 className="mt-1 text-2xl leading-8 font-semibold">
              {[q.data.vehicle.year, q.data.vehicle.make, q.data.vehicle.model, q.data.vehicle.trim].filter(Boolean).join(' ')}
            </h1>
            {q.data.vehicle.condition && <p className="text-sm text-text-muted">{q.data.vehicle.condition === 'new' ? t.newVehicle : t.usedVehicle}</p>}
          </section>

          <section className="rounded-lg border bg-card px-4 py-2" aria-label={t.payments}>
            <dl className="divide-y">
              <Row label={t.monthly} value={money(q.data.monthly_payment)} strong />
              <Row label={t.count} value={q.data.term_months ? t.months(q.data.term_months) : t.notSet} />
              <Row label={t.apr} value={q.data.apr === null ? t.notSet : `${q.data.apr.toFixed(2)}%`} />
              <Row label={t.total} value={money(q.data.total_of_payments)} strong />
              <Row label={t.cash} value={money(q.data.cash_price)} />
              <Row label={t.down} value={money(q.data.down_payment)} />
              <Row label={t.borrowed} value={money(q.data.amount_financed)} />
            </dl>
          </section>

          <section aria-label={t.addOns}>
            <h2 className="mb-2 text-base font-semibold">{t.addOns}</h2>
            {q.data.add_ons.length === 0 ? (
              <p className="text-[15px] text-text-muted">{t.noAddOns}</p>
            ) : (
              <ul className="space-y-2">
                {q.data.add_ons.map((a) => (
                  <li key={a.name} className="rounded-lg border bg-card px-4 py-3">
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="text-[15px] font-medium">{a.name}</span>
                      <span className="text-[15px] tabular-nums">{money(a.price)}</span>
                    </div>
                    <p className="mt-0.5 text-sm font-medium text-success">{a.note}</p>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-sm leading-5 text-text-muted">{t.addOnHelp}</p>
          </section>

          <section className="rounded-lg border bg-card px-4 py-3" aria-label={t.cancel}>
            <h2 className="flex items-center gap-2 text-base font-semibold">
              <CalendarClock className="size-4" aria-hidden="true" />
              {t.cancel}
            </h2>
            <p className="mt-1 text-[15px] leading-6">{q.data.three_day_notice.text}</p>
          </section>

          <section className="rounded-lg border bg-card px-4 py-3" aria-label={t.contact}>
            <h2 className="flex items-center gap-2 text-base font-semibold">
              <Phone className="size-4" aria-hidden="true" />
              {t.contact}
            </h2>
            <p className="mt-1 text-[15px] leading-6">
              {q.data.dealer.name}
              {q.data.dealer.city ? `, ${q.data.dealer.city}` : ''}
              {q.data.dealer.state_code ? `, ${q.data.dealer.state_code}` : ''}
            </p>
            {q.data.dealer.license_no && <p className="text-sm text-text-muted">{t.license(q.data.dealer.license_no)}</p>}
            <p className="mt-1 text-sm text-text-muted">{t.askFor(q.data.deal_reference)}</p>
          </section>

          <p className="flex items-start gap-2 text-xs leading-5 text-text-muted">
            <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            {t.footer(formatDateIn(lang, q.data.expires_at))}
          </p>
        </div>
      )}
    </main>
  )
}
