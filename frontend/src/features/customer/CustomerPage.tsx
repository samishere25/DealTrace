import { useQuery } from '@tanstack/react-query'
import { CalendarClock, Car, CircleAlert, Info, Phone, RotateCw } from 'lucide-react'
import { useEffect } from 'react'
import { useParams } from 'react-router'

import { Wordmark } from '@/components/common/Wordmark'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { ApiError, api } from '@/lib/api'
import { formatDate, formatMoney } from '@/lib/format'

function Row({ label, value, strong = false }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-[15px] text-text-muted">{label}</dt>
      <dd className={strong ? 'text-lg font-semibold tabular-nums text-text' : 'text-[15px] tabular-nums text-text'}>{value}</dd>
    </div>
  )
}

function money(v: number | null): string {
  return v === null ? 'Not set' : formatMoney(v)
}

/** /t/:token: the customer's own page, no sign-in. Plain English, large type, one column for a phone. */
export function CustomerPage() {
  const { token = '' } = useParams()
  const q = useQuery({ queryKey: ['public', 'customer', token], queryFn: () => api.customerSummary(token), retry: false })

  useEffect(() => {
    document.title = 'Your deal summary'
  }, [])

  return (
    <main className="mx-auto min-h-dvh max-w-md bg-background px-4 py-6 text-text">
      <header className="mb-5 flex items-center justify-between">
        <Wordmark />
        <span className="text-xs text-text-muted">Your deal summary</span>
      </header>

      {q.isPending ? (
        <div className="space-y-4" role="status" aria-label="Loading your deal">
          <Skeleton className="h-7 w-3/4" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : q.isError ? (
        <div role="alert" className="mt-10 flex flex-col items-center gap-3 text-center">
          <CircleAlert className="size-8 text-sev-high" aria-hidden="true" />
          <p className="text-[15px] leading-6">
            {q.error instanceof ApiError && q.error.code === 'NOT_FOUND'
              ? 'This link has expired or was turned off. Ask the dealer for a new one.'
              : 'We could not load your deal. Check your connection and try again.'}
          </p>
          {!(q.error instanceof ApiError && q.error.code === 'NOT_FOUND') && (
            <Button variant="secondary" onClick={() => void q.refetch()}>
              <RotateCw />
              Try again
            </Button>
          )}
        </div>
      ) : (
        <div className="space-y-5">
          <section>
            <p className="flex items-center gap-2 text-sm text-text-muted">
              <Car className="size-4" aria-hidden="true" />
              {q.data.prepared_for ? `Prepared for ${q.data.prepared_for}` : 'Your vehicle'} · {q.data.deal_reference}
            </p>
            <h1 className="mt-1 text-2xl leading-8 font-semibold">
              {[q.data.vehicle.year, q.data.vehicle.make, q.data.vehicle.model, q.data.vehicle.trim].filter(Boolean).join(' ')}
            </h1>
            {q.data.vehicle.condition && <p className="text-sm text-text-muted">{q.data.vehicle.condition === 'new' ? 'New vehicle' : 'Used vehicle'}</p>}
          </section>

          <section className="rounded-lg border bg-card px-4 py-2" aria-label="Your payments">
            <dl className="divide-y">
              <Row label="Monthly payment" value={money(q.data.monthly_payment)} strong />
              <Row label="Number of payments" value={q.data.term_months ? `${q.data.term_months} months` : 'Not set'} />
              <Row label="APR (yearly interest rate)" value={q.data.apr === null ? 'Not set' : `${q.data.apr.toFixed(2)}%`} />
              <Row label="Total of all payments" value={money(q.data.total_of_payments)} strong />
              <Row label="Cash price of the vehicle" value={money(q.data.cash_price)} />
              <Row label="Down payment" value={money(q.data.down_payment)} />
              <Row label="Amount borrowed" value={money(q.data.amount_financed)} />
            </dl>
          </section>

          <section aria-label="Add-ons">
            <h2 className="mb-2 text-base font-semibold">Add-on products</h2>
            {q.data.add_ons.length === 0 ? (
              <p className="text-[15px] text-text-muted">No add-on products are in this deal.</p>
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
            <p className="mt-2 text-sm leading-5 text-text-muted">
              You can buy the vehicle without any add-on. If you do not want one, ask the dealer to remove it before you sign.
            </p>
          </section>

          <section className="rounded-lg border bg-card px-4 py-3" aria-label="3-day notice">
            <h2 className="flex items-center gap-2 text-base font-semibold">
              <CalendarClock className="size-4" aria-hidden="true" />
              3-day right to cancel
            </h2>
            <p className="mt-1 text-[15px] leading-6">{q.data.three_day_notice.text}</p>
          </section>

          <section className="rounded-lg border bg-card px-4 py-3" aria-label="Dealer contact">
            <h2 className="flex items-center gap-2 text-base font-semibold">
              <Phone className="size-4" aria-hidden="true" />
              Questions? Contact the dealer
            </h2>
            <p className="mt-1 text-[15px] leading-6">
              {q.data.dealer.name}
              {q.data.dealer.city ? `, ${q.data.dealer.city}` : ''}
              {q.data.dealer.state_code ? `, ${q.data.dealer.state_code}` : ''}
            </p>
            {q.data.dealer.license_no && <p className="text-sm text-text-muted">Dealer license {q.data.dealer.license_no}</p>}
            <p className="mt-1 text-sm text-text-muted">Ask for the finance office and give the reference {q.data.deal_reference}.</p>
          </section>

          <p className="flex items-start gap-2 text-xs leading-5 text-text-muted">
            <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            This page is a summary to help you read your contract. The signed contract is what counts. This link works until {formatDate(q.data.expires_at)}.
            Sample data from a demo.
          </p>
        </div>
      )}
    </main>
  )
}
