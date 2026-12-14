import { ChevronDown, ShieldQuestion } from 'lucide-react'
import { Collapsible } from 'radix-ui'

import { useProviders } from '@/app/queries'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { Money } from '@/components/common/Money'
import { SkeletonCard } from '@/components/common/skeletons'
import { Skeleton } from '@/components/ui/skeleton'
import { VERDICT_STYLES, explainVerdict } from '@/features/deals/benefitText'
import { useBenefitChecks } from '@/features/deals/hooks'
import { formatMoney, formatPercent } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { BenefitCheck, BenefitVerdict, Deal, Product } from '@/types'

const BAR: Record<BenefitVerdict, string> = {
  'Likely benefit': 'bg-success',
  'Partial benefit': 'bg-sev-medium',
  'Little or no benefit': 'bg-sev-high',
}

function Input({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs leading-4 text-text-muted">{label}</dt>
      <dd className="mt-0.5 text-[13px] leading-[18px] text-text">{children}</dd>
    </div>
  )
}

function BenefitCard({ check, product, deal, provider }: { check: BenefitCheck; product: Product | undefined; deal: Deal; provider: string }) {
  const { inputs } = check
  const why = explainVerdict(check, product, deal.vehicle)
  return (
    <article className="flex flex-col rounded-lg border bg-card p-4" aria-label={`${product?.name ?? check.product_code} benefit check`}>
      <header className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-base leading-6 font-semibold text-text">{product?.name ?? check.product_code}</h3>
          <p className="text-xs leading-4 text-text-muted">
            {provider}
            {product ? ` · ${product.term_months} months${product.max_miles ? ` / ${product.max_miles.toLocaleString('en-US')} miles` : ''} · ` : ''}
            {product && <Money value={product.price} />}
          </p>
        </div>
        <span className={cn('inline-flex h-5 shrink-0 items-center rounded-md px-2 text-xs leading-4 font-medium whitespace-nowrap', VERDICT_STYLES[check.verdict])}>{check.verdict}</span>
      </header>

      <div className="mt-4">
        <div className="flex items-baseline justify-between">
          <span className="text-xs leading-4 text-text-muted">Benefit score</span>
          <span className="text-[13px] leading-[18px] font-medium text-text tabular-nums">{check.score} / 100</span>
        </div>
        <div role="meter" aria-label="Benefit score" aria-valuemin={0} aria-valuemax={100} aria-valuenow={check.score} aria-valuetext={`${check.score} out of 100, ${check.verdict}`} className="mt-1 h-2 overflow-hidden rounded-md bg-border">
          <div className={cn('h-full rounded-md transition-[width] duration-200 ease-out', BAR[check.verdict])} style={{ width: `${check.score}%` }} />
        </div>
      </div>

      <ul className="mt-4 list-disc space-y-1 pl-4 text-[13px] leading-[18px] text-text marker:text-text-muted">
        {check.reasons.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 border-t pt-3">
        <Input label="Loan-to-value">{formatPercent(inputs.ltv)}</Input>
        <Input label="Negative equity">{formatMoney(inputs.negative_equity)}</Input>
        <Input label="Warranty overlap">{inputs.warranty_overlap_months} months</Input>
        <Input label="Existing coverage">{inputs.existing_coverage}</Input>
      </dl>

      <Collapsible.Root className="mt-3 border-t pt-2">
        <Collapsible.Trigger className="group/why flex w-full items-center justify-between rounded-md py-1 text-[13px] leading-[18px] font-medium text-brand outline-none focus-visible:ring-2 focus-visible:ring-brand">
          Why this verdict
          <ChevronDown className="size-4 transition-transform duration-200 group-data-[state=open]/why:rotate-180" aria-hidden="true" />
        </Collapsible.Trigger>
        <Collapsible.Content>
          <ul className="mt-2 space-y-2 text-[13px] leading-5 text-text">
            {why.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </Collapsible.Content>
      </Collapsible.Root>
    </article>
  )
}

const TH_GROUP = 'border-r border-white/15 px-3 py-1.5 text-center text-xs leading-4 font-semibold last:border-r-0'
const TH = 'px-3 py-1.5 text-xs leading-4 font-medium whitespace-nowrap'
const TD = 'px-3 py-2 text-[13px] leading-[18px] whitespace-nowrap tabular-nums'

interface CoverageRow {
  check: BenefitCheck
  product: Product | undefined
  provider: string
}

/** Side-by-side comparison of every add-on: what was sold, the buyer's situation and the outcome. */
function CoverageComparison({ rows }: { rows: CoverageRow[] }) {
  return (
    <section className="overflow-hidden rounded-lg border bg-card" aria-label="Coverage comparison">
      <header className="flex items-baseline justify-between gap-4 bg-navy px-4 py-2.5">
        <h2 className="text-sm leading-5 font-semibold text-white">Coverage comparison</h2>
        <p className="text-xs leading-4 text-white/70">
          {rows.length} {rows.length === 1 ? 'add-on' : 'add-ons'} on the signed contract
        </p>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse">
          <thead className="bg-navy/90 text-white">
            <tr className="border-t border-white/15">
              <th scope="col" className={cn(TH_GROUP, 'text-left')} rowSpan={2}>
                Product
              </th>
              <th scope="colgroup" colSpan={3} className={TH_GROUP}>
                Contract
              </th>
              <th scope="colgroup" colSpan={4} className={TH_GROUP}>
                Buyer situation
              </th>
              <th scope="colgroup" colSpan={2} className={TH_GROUP}>
                Outcome
              </th>
            </tr>
            <tr className="border-t border-white/15">
              <th scope="col" className={cn(TH, 'text-left')}>Provider</th>
              <th scope="col" className={cn(TH, 'text-right')}>Term</th>
              <th scope="col" className={cn(TH, 'border-r border-white/15 text-right')}>Price</th>
              <th scope="col" className={cn(TH, 'text-right')}>Loan-to-value</th>
              <th scope="col" className={cn(TH, 'text-right')}>Negative equity</th>
              <th scope="col" className={cn(TH, 'text-right')}>Warranty overlap</th>
              <th scope="col" className={cn(TH, 'border-r border-white/15 text-left')}>Existing coverage</th>
              <th scope="col" className={cn(TH, 'text-right')}>Score</th>
              <th scope="col" className={cn(TH, 'text-left')}>Verdict</th>
            </tr>
          </thead>
          <tbody className="divide-y">
            {rows.map(({ check, product, provider }) => (
              <tr key={check.product_code} className="text-text even:bg-app/60 hover:bg-brand-subtle/50">
                <th scope="row" className={cn(TD, 'text-left font-medium')}>
                  {product?.name ?? check.product_code}
                </th>
                <td className={TD}>{provider || '—'}</td>
                <td className={cn(TD, 'text-right')}>{product ? `${product.term_months} mo` : '—'}</td>
                <td className={cn(TD, 'border-r text-right font-mono')}>{product ? <Money value={product.price} /> : '—'}</td>
                <td className={cn(TD, 'text-right')}>{formatPercent(check.inputs.ltv)}</td>
                <td className={cn(TD, 'text-right font-mono')}>{formatMoney(check.inputs.negative_equity)}</td>
                <td className={cn(TD, 'text-right')}>{check.inputs.warranty_overlap_months} mo</td>
                <td className={cn(TD, 'max-w-[220px] truncate border-r')} title={check.inputs.existing_coverage}>
                  {check.inputs.existing_coverage}
                </td>
                <td className={cn(TD, 'bg-brand-subtle/70 text-right font-semibold')}>{check.score}</td>
                <td className={cn(TD, 'bg-brand-subtle/70')}>
                  <span className={cn('inline-flex h-5 items-center rounded-md px-2 text-xs leading-4 font-medium', VERDICT_STYLES[check.verdict])}>{check.verdict}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** One card per add-on product on the signed contract. */
export function BenefitTab({ deal }: { deal: Deal }) {
  const checks = useBenefitChecks(deal.id)
  const providers = useProviders()
  const products = deal.versions[deal.versions.length - 1]?.products ?? []

  if (checks.isPending) {
    return (
      <div className="grid gap-4 lg:grid-cols-2" role="status" aria-label="Loading benefit checks">
        {[0, 1].map((i) => (
          <SkeletonCard key={i}>
            <div className="flex items-start justify-between">
              <div className="space-y-2">
                <Skeleton className="h-4 w-40" />
                <Skeleton className="h-3 w-56" />
              </div>
              <Skeleton className="h-5 w-24" />
            </div>
            <Skeleton className="mt-5 h-2 w-full" />
            <div className="mt-5 space-y-2">
              <Skeleton className="h-3.5 w-full" />
              <Skeleton className="h-3.5 w-5/6" />
            </div>
            <div className="mt-5 grid grid-cols-2 gap-3 border-t pt-3">
              {[0, 1, 2, 3].map((k) => (
                <Skeleton key={k} className="h-8" />
              ))}
            </div>
          </SkeletonCard>
        ))}
      </div>
    )
  }
  if (checks.isError) {
    return (
      <div className="rounded-lg border bg-card">
        <ErrorState error={checks.error} onRetry={() => checks.refetch()} />
      </div>
    )
  }
  if (checks.data.length === 0) {
    return (
      <div className="rounded-lg border bg-card">
        <EmptyState icon={ShieldQuestion} title="This deal has no add-on products to check." />
      </div>
    )
  }
  const rows: CoverageRow[] = checks.data.map((check) => {
    const product = products.find((p) => p.code === check.product_code)
    const provider = providers.data?.find((p) => p.id === product?.provider_id)?.name ?? product?.provider_id ?? ''
    return { check, product, provider }
  })
  return (
    <div className="flex flex-col gap-4">
      <CoverageComparison rows={rows} />
      <div className="grid gap-4 lg:grid-cols-2">
        {rows.map(({ check, product, provider }) => (
          <BenefitCard key={check.product_code} check={check} product={product} deal={deal} provider={provider} />
        ))}
      </div>
    </div>
  )
}
