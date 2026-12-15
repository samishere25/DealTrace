import { Info } from 'lucide-react'

import { RiskRing } from '@/components/common/RiskScore'
import { Money } from '@/components/common/Money'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { formatMoney } from '@/lib/format'
import { riskBand } from '@/lib/risk'
import type { Deal } from '@/types'

const BAND_WORDS = { high: 'High risk', medium: 'Medium risk', low: 'Low risk' } as const

function Cell({ label, children, note }: { label: string; children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="text-xs leading-4 text-text-muted">{label}</p>
      <div className="mt-1 text-2xl leading-8 font-semibold tracking-tight text-text tabular-nums">{children}</div>
      {note}
    </div>
  )
}

/** Which findings claim which dollars, and which pools add to the net. */
function ExposureBreakdown({ deal }: { deal: Deal }) {
  return (
    <Popover>
      <PopoverTrigger className="inline-flex items-center gap-1 rounded-sm text-xs leading-4 text-text-muted underline-offset-2 hover:text-text hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
        <Info className="size-3.5" aria-hidden="true" />
        How it's counted
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 text-sm">
        <p className="font-medium text-text">Each dollar counted once</p>
        <p className="mt-1 text-xs leading-5 text-text-muted">
          Findings that point at the same money share one pool. A change in total of payments already contains the added products and finance charge,
          so only the larger side is counted.
        </p>
        <ul className="mt-3 flex flex-col gap-2">
          {deal.exposure_pools.map((p) => (
            <li key={p.pool} className="flex items-start justify-between gap-3 text-xs leading-5">
              <span className="min-w-0">
                <span className={p.counted ? 'text-text' : 'text-text-muted line-through'}>{p.label}</span>
                <span className="block text-text-muted">
                  {p.findings.join(', ')}
                  {!p.counted && ' · already covered'}
                </span>
              </span>
              <span className={p.counted ? 'font-mono text-text tabular-nums' : 'font-mono text-text-muted tabular-nums'}>{formatMoney(p.amount)}</span>
            </li>
          ))}
        </ul>
        <div className="mt-3 flex justify-between border-t pt-2 text-xs leading-5">
          <span className="font-medium text-text">Net refund exposure</span>
          <span className="font-mono font-medium text-text tabular-nums">{formatMoney(deal.net_refund_exposure)}</span>
        </div>
        <div className="flex justify-between text-xs leading-5 text-text-muted">
          <span>Upper bound (every finding added up)</span>
          <span className="font-mono tabular-nums">{formatMoney(deal.refund_exposure)}</span>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** Risk score ring, the two exposures and the open finding count. */
export function DealSummaryStrip({ deal }: { deal: Deal }) {
  const overlaps = deal.refund_exposure - deal.net_refund_exposure > 0.005
  return (
    <div className="grid grid-cols-2 gap-x-6 gap-y-4 rounded-lg border bg-card p-4 md:grid-cols-4">
      <div className="flex items-center gap-3">
        <RiskRing score={deal.risk_score} size={56} />
        <div>
          <p className="text-xs leading-4 text-text-muted">Risk score</p>
          <p className="mt-1 text-sm leading-5 font-medium text-text">{BAND_WORDS[riskBand(deal.risk_score)]}</p>
        </div>
      </div>
      <Cell
        label="Refund exposure"
        note={
          deal.exposure_pools.length > 0 && (
            <div className="mt-1 flex flex-col items-start gap-0.5">
              {overlaps && (
                <span className="text-xs leading-4 text-text-muted tabular-nums">Upper bound {formatMoney(deal.refund_exposure)}</span>
              )}
              <ExposureBreakdown deal={deal} />
            </div>
          )
        }
      >
        <Money value={deal.net_refund_exposure} />
      </Cell>
      <Cell label="Customer exposure">
        <Money value={deal.customer_exposure} />
      </Cell>
      <Cell label="Open findings">{deal.open_findings}</Cell>
    </div>
  )
}
