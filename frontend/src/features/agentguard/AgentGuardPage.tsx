import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Bot, Play, ShieldCheck, ShieldX, TriangleAlert } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'

import { EmptyState } from '@/components/common/EmptyState'
import { ErrorState } from '@/components/common/ErrorState'
import { MonoId } from '@/components/common/MonoId'
import { PageHeader } from '@/components/common/PageHeader'
import { SectionCard } from '@/components/common/SectionCard'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import type * as G from '@/types/api.gen'

/** An electric vehicle whose own menu passes every rule, so the demo shows the oil-change plan alone being blocked. */
const DEMO_DEAL = 'DT-20009'

const DECISION: Record<G.AgentCheckOut['decision'], { label: string; icon: typeof ShieldX; classes: string }> = {
  block: { label: 'BLOCK', icon: ShieldX, classes: 'bg-sev-critical/10 text-sev-critical border-sev-critical/30' },
  allow_with_warnings: { label: 'ALLOW WITH WARNINGS', icon: TriangleAlert, classes: 'bg-sev-medium/10 text-sev-medium border-sev-medium/30' },
  allow: { label: 'ALLOW', icon: ShieldCheck, classes: 'bg-sev-low/10 text-sev-low border-sev-low/30' },
}

const CURL = `curl -X POST \\
  http://localhost:8000/api/v1/agent/precheck \\
  -H "X-API-Key: <your agent key>" \\
  -H "Content-Type: application/json" \\
  -d '{
    "deal_id": "${DEMO_DEAL}",
    "agent": "F&I menu agent",
    "menu": {
      "apr": "6.9", "term_months": 60,
      "down_payment": "5000.00",
      "products": [{
        "product_type": "MAINTENANCE",
        "price": "899.00",
        "coverage": {"oil_changes": true}
      }]
    }
  }'`

const MCP = `{
  "mcpServers": {
    "dealtrace": {
      "command": "docker",
      "args": [
        "compose", "-p", "dealtrace-win",
        "exec", "-T",
        "-e", "DEALTRACE_API_KEY=<your agent key>",
        "api", "dealtrace", "agent", "mcp"
      ]
    }
  }
}`

function CheckResult({ check }: { check: G.AgentCheckOut }) {
  const d = DECISION[check.decision]
  const Icon = d.icon
  return (
    <div className="mt-2 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn('inline-flex h-6 items-center gap-1.5 rounded-md border px-2 text-xs leading-4 font-semibold', d.classes)}>
          <Icon className="size-3.5" aria-hidden="true" />
          {d.label}
        </span>
        <span className="text-xs leading-4 text-text-muted">{check.rules_checked} rules checked</span>
        <span className="ml-auto flex items-center gap-1.5 text-xs leading-4 text-text-muted">
          {check.audit_action}
          <MonoId value={check.audit_hash} display={check.audit_hash.slice(0, 12)} />
        </span>
      </div>
      {check.reasons.map((r) => (
        <div key={r.rule_key} className="rounded-md border bg-card p-3">
          <p className="text-[13px] leading-[18px] font-medium text-text">{r.title}</p>
          <p className="mt-0.5 text-xs leading-4 text-text-muted">
            {r.label} ·{' '}
            <Link to={`/rules/${r.rule_key}/blast-radius`} className="font-mono hover:underline">
              {r.rule_key}
            </Link>
          </p>
          <blockquote className="mt-2 border-l-2 pl-3 text-[13px] leading-5 text-text">
            “{r.quote}”
            <footer className="mt-1 text-xs leading-4 text-text-muted">
              {r.document} {r.section}
            </footer>
          </blockquote>
          <p className="mt-2 text-xs leading-4 text-text">
            <span className="font-medium">Suggested fix:</span> {r.suggested_fix}
          </p>
        </div>
      ))}
    </div>
  )
}

/**
 * The agent guardrail. AI agents (an F&I menu agent, for example) call DealTrace's pre-sign check before they offer a
 * menu: over the API with their own key, or as the dealtrace_precheck MCP tool. A CARS Act problem blocks the offer,
 * with the law quoted, and every check is a row in the hash-chained audit log.
 */
export function AgentGuardPage() {
  const [dealId, setDealId] = useState(DEMO_DEAL)
  const queryClient = useQueryClient()
  const demo = useMutation({
    mutationFn: (deal: string) => api.runAgentDemo(deal),
    onSuccess: (out) => {
      const last = [...out.steps].reverse().find((s) => s.check)?.check
      toast.success(last ? `Agent demo finished: ${DECISION[last.decision].label.toLowerCase()} on the final menu` : 'Agent demo finished')
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'The agent demo could not run. Try again.'),
  })

  function run(e: FormEvent) {
    e.preventDefault()
    if (dealId.trim()) demo.mutate(dealId)
  }

  return (
    <>
      <PageHeader
        breadcrumbs={[{ label: 'Tools' }, { label: 'Agent guardrail' }]}
        title="Agent guardrail"
        subtitle="AI agents ask DealTrace before they offer a menu to a buyer. A CARS Act problem blocks the offer, with the law quoted."
        icon={Bot}
      />
      <div className="flex flex-col gap-4">
        <SectionCard
          title="Run the agent demo"
          description="A scripted F&I agent adds a maintenance plan with oil changes to an electric vehicle's menu and asks DealTrace first. Both checks go through the same rules as the API and are written to the audit log."
        >
          <form onSubmit={run} className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1.5">
              <span className="text-[13px] leading-[18px] font-medium">Deal number</span>
              <Input value={dealId} onChange={(e) => setDealId(e.target.value)} className="w-[200px] font-mono" placeholder={DEMO_DEAL} />
            </label>
            <Button type="submit" disabled={demo.isPending || !dealId.trim()}>
              <Play />
              {demo.isPending ? 'Running…' : 'Run the agent demo'}
            </Button>
            <span className="text-[13px] leading-[18px] text-text-muted">{DEMO_DEAL} is an electric vehicle whose own menu passes every rule.</span>
          </form>
        </SectionCard>

        {demo.isError && (
          <div className="rounded-lg border bg-card">
            <ErrorState error={demo.error} onRetry={() => demo.mutate(dealId)} />
          </div>
        )}
        {demo.isPending && (
          <div className="space-y-3 rounded-lg border bg-card p-4" role="status" aria-label="Running the agent demo">
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-4 w-1/2" />
          </div>
        )}

        {demo.data ? (
          <SectionCard title={`What happened on ${demo.data.deal_id}`} description={`Agent: ${demo.data.agent}. Each DealTrace answer is one audit row.`}>
            <ol className="space-y-4">
              {demo.data.steps.map((s) => (
                <li key={s.step} className="flex gap-3">
                  <span
                    className={cn(
                      'mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full border',
                      s.actor === 'agent' ? 'bg-bg-subtle text-text-muted' : 'bg-brand-subtle text-brand',
                    )}
                    aria-hidden="true"
                  >
                    {s.actor === 'agent' ? <Bot className="size-4" /> : <ShieldCheck className="size-4" />}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs leading-4 font-medium text-text-muted">
                      Step {s.step} · {s.actor === 'agent' ? 'The agent' : 'DealTrace'}
                    </p>
                    <p className="text-[13px] leading-5 text-text">{s.text}</p>
                    {s.check && <CheckResult check={s.check} />}
                  </div>
                </li>
              ))}
            </ol>
            <p className="mt-4 border-t pt-3 text-xs leading-4 text-text-muted">
              Nothing about the deal is changed: each check is a dry run. See every check in the{' '}
              <Link to="/audit" className="text-brand hover:underline">
                audit log
              </Link>{' '}
              (action AGENT_PRECHECK, actor type ai).
            </p>
          </SectionCard>
        ) : (
          !demo.isPending &&
          !demo.isError && <EmptyState icon={Bot} title="Run the demo to see an agent blocked and then allowed." />
        )}

        <SectionCard title="Connect an agent" description="The same check, for a real agent: an API key with the precheck:run scope, over HTTP or as an MCP tool.">
          <div className="grid gap-4 xl:grid-cols-2">
            <div className="min-w-0 space-y-2">
              <p className="text-[13px] leading-[18px] font-medium">1. Create a key (shown once)</p>
              <pre className="whitespace-pre-wrap break-words rounded-md border bg-bg-subtle p-3 font-mono text-xs leading-5">
                docker compose -p dealtrace-win exec api dealtrace agent key --name &quot;F&amp;I menu agent&quot;
              </pre>
              <p className="text-[13px] leading-[18px] font-medium">2. Call the API before offering a menu</p>
              <pre className="whitespace-pre-wrap break-words rounded-md border bg-bg-subtle p-3 font-mono text-xs leading-5">{CURL}</pre>
            </div>
            <div className="min-w-0 space-y-2">
              <p className="text-[13px] leading-[18px] font-medium">Or add the MCP tool dealtrace_precheck to an agent</p>
              <pre className="whitespace-pre-wrap break-words rounded-md border bg-bg-subtle p-3 font-mono text-xs leading-5">{MCP}</pre>
              <p className="text-xs leading-4 text-text-muted">
                The answer is block, allow_with_warnings or allow, with the cited section and a suggested fix for each rule that fired. Keep keys out of chat
                and source control.
              </p>
            </div>
          </div>
        </SectionCard>
      </div>
    </>
  )
}
