import { Scale } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { useCan } from '@/app/permissions'
import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { LoadingTable } from '@/components/common/LoadingTable'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { PageHeader } from '@/components/common/PageHeader'
import { FilterBarSkeleton } from '@/components/common/skeletons'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { RuleSheet } from '@/features/rules/components/RuleSheet'
import { RulesTable } from '@/features/rules/components/RulesTable'
import { ToggleRuleDialog } from '@/features/rules/components/ToggleRuleDialog'
import { useRules, useToggleRule } from '@/features/rules/hooks'
import { inTab, parseRuleTab, RULE_TABS, TAB_LABEL, type RuleTab } from '@/lib/ruleStage'

const ANY = '__any__'

export function RulesPage() {
  const [params, setParams] = useSearchParams()
  const jurisdiction = params.get('jurisdiction')
  const openRule = params.get('rule')
  const tab = parseRuleTab(params.get('show'))
  const all = useRules(null)
  const filtered = useRules(jurisdiction)
  const toggle = useToggleRule()
  const canToggle = useCan('pause_rule')
  const [change, setChange] = useState<{ id: string; enabled: boolean } | null>(null)
  const query = jurisdiction ? filtered : all

  const setParam = (key: string, value: string | null) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      if (value) next.set(key, value)
      else next.delete(key)
      return next
    })

  const jurisdictions = [...new Set(all.data?.items.map((r) => r.jurisdiction) ?? [])]
  const loaded = query.data?.items ?? []
  const rules = loaded.filter((r) => inTab(r, tab))
  const count = (t: RuleTab) => loaded.filter((r) => inTab(r, t)).length
  // Waiting and Retired appear only when they hold something; Active, Rejected and All always show.
  const tabs = RULE_TABS.filter((t) => t === 'active' || t === 'all' || t === 'rejected' || count(t) > 0)

  const header = (
    <PageHeader
      breadcrumbs={[{ label: 'Compliance' }, { label: 'Rules' }]}
      title="Rules"
      subtitle="Rules in force on each deal date. AI drafts the validation chain or a reviewer rejected stay listed for the record."
    />
  )

  if (!query.data) {
    return (
      <>
        {header}
        {query.isError ? (
          <div className="rounded-lg border bg-card">
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          </div>
        ) : (
          <div className="flex flex-col gap-4" aria-busy="true">
            <FilterBarSkeleton tabs={0} filters={1} className="justify-start" />
            <LoadingTable rows={9} columns={[{ width: 'w-28' }, { width: 'w-52' }, { width: 'w-20' }, { width: 'w-44' }, { width: 'w-24' }, { width: 'w-10' }, { width: 'w-24' }, { width: 'w-9', align: 'right' }]} />
          </div>
        )}
      </>
    )
  }

  return (
    <>
      {header}
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <Tabs value={tab} onValueChange={(v) => setParam('show', v === 'active' ? null : v)}>
            <TabsList className="h-9 gap-0.5 rounded-lg border bg-surface p-[3px] group-data-[orientation=horizontal]/tabs:h-9">
              {tabs.map((t) => (
                <TabsTrigger
                  key={t}
                  value={t}
                  className="h-full flex-none px-3 text-[13px] text-text-muted data-[state=active]:border-brand/15 data-[state=active]:bg-brand-subtle data-[state=active]:text-brand data-[state=active]:shadow-none"
                >
                  {TAB_LABEL[t]}
                  <span className="rounded-md border px-1.5 text-xs leading-4 font-medium tabular-nums">{count(t)}</span>
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <Select value={jurisdiction ?? ANY} onValueChange={(v) => setParam('jurisdiction', v === ANY ? null : v)}>
            <SelectTrigger size="sm" aria-label="Jurisdiction" className="w-[200px] bg-surface text-[13px]">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ANY}>All jurisdictions</SelectItem>
              {jurisdictions.map((j) => (
                <SelectItem key={j} value={j}>
                  {j}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {jurisdiction && (
            <Button variant="ghost" size="sm" onClick={() => setParam('jurisdiction', null)}>
              Clear filter
            </Button>
          )}
          <p className="ml-auto text-[13px] leading-[18px] text-text-muted tabular-nums" aria-live="polite">
            {count('active')} in force{jurisdiction ? ` in ${jurisdiction}` : ''}
          </p>
        </div>

        {query.isError && (
          <div className="rounded-lg border bg-card">
            <ErrorState error={query.error} onRetry={() => query.refetch()} />
          </div>
        )}
        {!query.isError && rules.length === 0 && (
          <div className="rounded-lg border bg-card">
            <EmptyState
              icon={Scale}
              title={jurisdiction ? `No ${TAB_LABEL[tab].toLowerCase()} rules in ${jurisdiction}.` : `No ${TAB_LABEL[tab].toLowerCase()} rules.`}
              action={{ label: 'Show all rules', onClick: () => setParams(new URLSearchParams()) }}
            />
          </div>
        )}
        {!query.isError && rules.length > 0 && !canToggle && <NoPermissionNote action="pause_rule" />}
        {!query.isError && rules.length > 0 && (
          <RulesTable
            canToggle={canToggle}
            rules={rules}
            stale={query.isPlaceholderData}
            onOpen={(id) => setParam('rule', id)}
            onToggle={(id, enabled) => setChange({ id, enabled })}
          />
        )}
      </div>

      <RuleSheet ruleId={openRule} onClose={() => setParam('rule', null)} />
      <ToggleRuleDialog
        change={change}
        pending={toggle.isPending}
        onClose={() => setChange(null)}
        onConfirm={(reason) => {
          if (!change) return
          toggle.mutate({ ...change, reason }, { onSettled: () => setChange(null) })
        }}
      />
    </>
  )
}
