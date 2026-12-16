import { Link } from 'react-router'

import { useCan } from '@/app/permissions'
import { Money } from '@/components/common/Money'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { SectionCard } from '@/components/common/SectionCard'
import { StatusBadge } from '@/components/common/StatusBadge'
import { UserAvatar } from '@/components/common/UserAvatar'
import { Button } from '@/components/ui/button'
import { LegalNoteCard } from '@/features/queue/components/LegalNoteCard'
import { DECISION_CONFIG } from '@/features/queue/decisions'
import { formatDateTime } from '@/lib/format'
import type { DecisionAction, FindingDetail } from '@/types'

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 py-2">
      <dt className="text-[13px] leading-[18px] text-text-muted">{label}</dt>
      <dd className="min-w-0 text-right text-[13px] leading-[18px] text-text">{children}</dd>
    </div>
  )
}

/** Status and the four decisions, then the facts: assignee, exposures, deal and dates. */
export function FindingSidebar({ detail, onDecide }: { detail: FindingDetail; onDecide: (action: DecisionAction) => void }) {
  const { finding, deal, dealer, assignee } = detail
  const canDecide = useCan('decide_finding')
  const canAddLegalNote = useCan('add_legal_note')
  return (
    <div className="flex flex-col gap-4 lg:sticky lg:top-0 lg:self-start">
      <SectionCard title="Decision" description="Human review before the lender funds the deal">
        <div className="flex items-center justify-between gap-4">
          <span className="text-[13px] leading-[18px] text-text-muted">Status</span>
          <StatusBadge status={finding.status} />
        </div>
        <div className="mt-3 grid grid-cols-2 gap-2">
          {DECISION_CONFIG.map((d, i) => {
            const Icon = d.icon
            return (
              <Button key={d.action} variant={i === 0 ? 'default' : 'secondary'} size="sm" disabled={!canDecide} onClick={() => onDecide(d.action)}>
                <Icon />
                {d.label}
              </Button>
            )
          })}
        </div>
        {!canDecide && <NoPermissionNote action="decide_finding" className="mt-3" />}
      </SectionCard>

      {canAddLegalNote && <LegalNoteCard detail={detail} />}

      <SectionCard title="Details">
        <dl className="-my-2 divide-y">
          <Row label="Assignee">
            {assignee ? (
              <span className="inline-flex items-center gap-2">
                <UserAvatar name={assignee.name} initials={assignee.initials} />
                {assignee.name}
              </span>
            ) : (
              <span className="text-text-muted">Unassigned</span>
            )}
          </Row>
          <Row label="Refund exposure">
            <Money mono value={finding.refund_exposure} />
          </Row>
          <Row label="Customer exposure">
            <Money mono value={finding.customer_exposure} />
          </Row>
          <Row label="Deal">
            <Link to={`/deals/${deal.id}`} className="font-mono text-xs text-brand hover:underline">
              {deal.id}
            </Link>
          </Row>
          <Row label="Customer">{deal.customer_display}</Row>
          <Row label="Vehicle">
            {deal.vehicle.year} {deal.vehicle.make} {deal.vehicle.model}
          </Row>
          <Row label="Rooftop">{dealer.name}</Row>
          <Row label="Versions">
            v{finding.version_from} to v{finding.version_to}
          </Row>
          <Row label="Detected">{formatDateTime(finding.detected_at)}</Row>
        </dl>
      </SectionCard>
    </div>
  )
}
