import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleAlert, CircleCheck, LoaderCircle, ShieldCheck, TriangleAlert } from 'lucide-react'
import { useMemo, useState } from 'react'
import { toast } from 'sonner'

import { useCan } from '@/app/permissions'
import { ErrorState } from '@/components/common/ErrorState'
import { NoPermissionNote } from '@/components/common/NoPermissionNote'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { useDebouncedValue } from '@/features/deals/hooks'
import {
  DISCLOSURES,
  LEVEL_TEXT,
  MENU_PRODUCTS,
  TERM_OPTIONS,
  formError,
  productName,
  toForm,
  toMenu,
  toggleDisclosure,
  toggleProduct,
  type GuardLevel,
  type MenuForm,
} from '@/features/presign/menu'
import { api, type PrecheckResult } from '@/lib/api'
import { formatDateTime, formatMoney } from '@/lib/format'
import { cn } from '@/lib/utils'

const MIN_REASON = 10

const LEVEL_STYLE: Record<GuardLevel, { box: string; icon: typeof CircleAlert; iconClass: string }> = {
  red: { box: 'border-sev-critical/30 bg-sev-critical/10', icon: CircleAlert, iconClass: 'text-sev-critical' },
  amber: { box: 'border-sev-medium/40 bg-sev-medium/10', icon: TriangleAlert, iconClass: 'text-sev-medium' },
  green: { box: 'border-success/30 bg-success/10', icon: CircleCheck, iconClass: 'text-success' },
}

function StatusBanner({ level, count, pending }: { level: GuardLevel; count: number; pending: boolean }) {
  const style = LEVEL_STYLE[level]
  const Icon = style.icon
  return (
    <div className={cn('flex items-start gap-2.5 rounded-md border px-3 py-2.5', style.box)} role="status" aria-live="polite">
      <Icon className={cn('mt-0.5 size-4 shrink-0', style.iconClass)} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-text">
          {LEVEL_TEXT[level].title}
          {count > 0 && <span className="font-normal text-text-muted"> · {count} warning{count === 1 ? '' : 's'}</span>}
        </p>
        <p className="text-xs leading-4 text-text-muted">{LEVEL_TEXT[level].body}</p>
      </div>
      {pending && <LoaderCircle className="size-4 shrink-0 animate-spin text-text-muted" aria-label="Checking" />}
    </div>
  )
}

function WarningCard({ w }: { w: PrecheckResult['warnings'][number] }) {
  const red = w.level === 'red'
  return (
    <li className={cn('rounded-md border bg-card p-3', red ? 'border-sev-critical/30' : 'border-sev-medium/40')}>
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={cn(
            'inline-flex h-5 items-center rounded px-1.5 text-[11px] font-medium uppercase tracking-wide',
            red ? 'bg-sev-critical/10 text-sev-critical' : 'bg-sev-medium/10 text-sev-medium',
          )}
        >
          {red ? 'CARS Act' : 'Policy'}
        </span>
        <span className="text-sm font-medium text-text">{w.title}</span>
      </div>
      <p className="mt-1 text-xs leading-4 text-text-muted">
        {w.label} · {w.document} {w.section} · {w.rule_key} v{w.rule_version}
      </p>
      <blockquote className="mt-2 border-l-2 pl-2.5 text-xs leading-5 text-text italic">“{w.quote}”</blockquote>
      <p className="mt-0.5 text-[11px] leading-4 text-text-muted">Quoted for review, not legal advice.</p>
      <p className="mt-2 text-[13px] leading-5 text-text">
        <span className="font-medium">Why: </span>
        {w.reason}
      </p>
      <p className="mt-1 text-[13px] leading-5 text-text">
        <span className="font-medium">Suggested fix: </span>
        {w.suggested_fix}
      </p>
    </li>
  )
}

function Figure({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="min-w-0">
      <p className="text-[11px] leading-4 text-text-muted">{label}</p>
      <p className="text-sm font-medium tabular-nums text-text">{value === null ? '–' : formatMoney(value)}</p>
    </div>
  )
}

interface EditorProps {
  form: MenuForm
  recorded: string[]
  onChange: (next: MenuForm) => void
}

function MenuEditor({ form, recorded, onChange }: EditorProps) {
  const terms = useMemo(() => [...new Set([...TERM_OPTIONS, form.term_months])].sort((a, b) => a - b), [form.term_months])
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-3 gap-3">
        <div className="space-y-1.5">
          <Label htmlFor="ps-apr">APR %</Label>
          <Input id="ps-apr" inputMode="decimal" value={form.apr} onChange={(e) => onChange({ ...form, apr: e.target.value })} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="ps-term">Term</Label>
          <Select value={String(form.term_months)} onValueChange={(v) => onChange({ ...form, term_months: Number(v) })}>
            <SelectTrigger id="ps-term" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {terms.map((t) => (
                <SelectItem key={t} value={String(t)}>
                  {t} months
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="ps-down">Down payment $</Label>
          <Input id="ps-down" inputMode="decimal" value={form.down_payment} onChange={(e) => onChange({ ...form, down_payment: e.target.value })} />
        </div>
      </div>

      <fieldset className="space-y-1.5">
        <legend className="mb-1.5 text-xs font-medium text-text">Add-on products</legend>
        {MENU_PRODUCTS.map((p) => {
          const item = form.products.find((x) => x.product_type === p.type)
          return (
            <div key={p.type} className="flex items-center gap-2.5">
              <Checkbox
                id={`ps-p-${p.type}`}
                checked={item !== undefined}
                onCheckedChange={() => onChange(toggleProduct(form, p.type, '500'))}
              />
              <Label htmlFor={`ps-p-${p.type}`} className="flex-1 font-normal">
                {p.name}
              </Label>
              <Input
                aria-label={`${p.name} price`}
                inputMode="decimal"
                className="h-7 w-28 text-right tabular-nums"
                disabled={item === undefined}
                value={item?.price ?? ''}
                onChange={(e) =>
                  onChange({ ...form, products: form.products.map((x) => (x.product_type === p.type ? { ...x, price: e.target.value } : x)) })
                }
              />
            </div>
          )
        })}
      </fieldset>

      <div className="flex items-center justify-between gap-3 rounded-md border px-3 py-2">
        <Label htmlFor="ps-compare" className="font-normal">
          The menu shows a lower-payment option (for example a longer term)
        </Label>
        <Switch id="ps-compare" checked={form.compares_lower_payment} onCheckedChange={(v) => onChange({ ...form, compares_lower_payment: v })} />
      </div>

      <fieldset className="space-y-1.5">
        <legend className="mb-1.5 text-xs font-medium text-text">Written disclosures given with the menu</legend>
        {DISCLOSURES.map((d) => {
          const fixed = recorded.includes(d.type)
          return (
            <div key={d.type} className="flex items-center gap-2.5">
              <Checkbox
                id={`ps-d-${d.type}`}
                checked={fixed || form.disclosures.includes(d.type)}
                disabled={fixed}
                onCheckedChange={() => onChange(toggleDisclosure(form, d.type))}
              />
              <Label htmlFor={`ps-d-${d.type}`} className="font-normal">
                {d.label}
                {fixed && <span className="ml-1.5 text-xs text-text-muted">(already recorded on the deal)</span>}
              </Label>
            </div>
          )
        })}
      </fieldset>

      <div className="space-y-1.5">
        <Label htmlFor="ps-reason">Reason code for APR or term changes (optional)</Label>
        <Input id="ps-reason" maxLength={40} placeholder="e.g. CUSTOMER_REQUEST" value={form.reason_code} onChange={(e) => onChange({ ...form, reason_code: e.target.value })} />
      </div>
    </div>
  )
}

interface PreSignPanelProps {
  dealId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}

/** The pre-signing guard: re-checks the draft menu against every active rule on each change. */
export function PreSignPanel({ dealId, open, onOpenChange }: PreSignPanelProps) {
  const queryClient = useQueryClient()
  // The user's edits; until the first edit the form is the deal's current menu from the first check.
  const [edited, setForm] = useState<MenuForm | null>(null)
  const [overrideOpen, setOverrideOpen] = useState(false)
  // Anyone who can see the deal may run the check; accepting the terms is for compliance and this rooftop's F&I manager.
  const canAccept = useCan('add_finding_notes')
  const [reason, setReason] = useState('')

  const initial = useQuery({ queryKey: ['precheck', dealId, 'current'], queryFn: () => api.precheck(dealId), enabled: open, staleTime: 0 })
  const recordedForm = useMemo(() => (initial.data ? toForm(initial.data.menu) : null), [initial.data])
  const form = edited ?? recordedForm

  const error = form ? formError(form) : null
  const menuKey = form && !error ? JSON.stringify(toMenu(form)) : null
  const debouncedKey = useDebouncedValue(menuKey, 400)
  const check = useQuery({
    queryKey: ['precheck', dealId, debouncedKey],
    queryFn: () => api.precheck(dealId, JSON.parse(debouncedKey ?? 'null') as ReturnType<typeof toMenu>),
    enabled: open && debouncedKey !== null,
    placeholderData: keepPreviousData,
    initialData: () => (initial.data && debouncedKey === JSON.stringify(toMenu(toForm(initial.data.menu))) ? initial.data : undefined),
  })
  const result = check.data ?? initial.data
  const pending = check.isFetching || (menuKey !== debouncedKey && menuKey !== null)

  const accept = useMutation({
    mutationFn: (overrideReason?: string) => api.acceptTerms(dealId, toMenu(form as MenuForm), overrideReason),
    onSuccess: (out) => {
      setOverrideOpen(false)
      setReason('')
      void queryClient.invalidateQueries({ queryKey: ['audit'] })
      toast.success(
        out.overridden
          ? `Terms accepted with an override. PRECHECK_OVERRIDDEN is in the audit chain (${out.red_rule_keys.length} CARS Act warning${out.red_rule_keys.length === 1 ? '' : 's'}).`
          : 'Terms accepted. The check result is in the audit chain.',
      )
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not accept the terms. Try again.'),
  })

  function reset() {
    setForm(null)
    toast.success('Menu reset to the deal as recorded')
  }

  function onAccept() {
    if (!result || error) return
    if (result.status === 'red') setOverrideOpen(true)
    else accept.mutate(undefined)
  }

  function close(next: boolean) {
    onOpenChange(next)
    if (!next) setForm(null)
  }

  return (
    <Sheet open={open} onOpenChange={close}>
      <SheetContent side="right" className="w-full gap-0 sm:max-w-[560px]">
        <SheetHeader className="gap-1 border-b pr-12">
          <SheetTitle className="flex items-center gap-2">
            <ShieldCheck className="size-4 text-brand" aria-hidden="true" />
            Pre-sign check
          </SheetTitle>
          <SheetDescription>
            A dry run of the active rules on this menu before the customer accepts the terms. Nothing changes on the deal and no finding is
            opened; each new result is logged in the audit chain.
          </SheetDescription>
        </SheetHeader>

        {initial.isError ? (
          <ErrorState error={initial.error} onRetry={() => void initial.refetch()} compact />
        ) : !result || !form ? (
          <div className="space-y-3 p-4" role="status" aria-label="Checking the menu">
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-3.5 w-40" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : (
          <>
            <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
              <StatusBanner level={result.status} count={result.warnings.length} pending={pending} />
              {result.terms_accepted_at && (
                <p className="text-xs leading-4 text-text-muted">
                  This deal's terms were accepted on {formatDateTime(result.terms_accepted_at)}. The check replays the menu as if the customer were accepting it
                  now, so you can see what the guard would have shown.
                </p>
              )}
              <div className="grid grid-cols-3 gap-3 rounded-md border bg-surface px-3 py-2.5">
                <Figure label="Monthly payment" value={result.figures.monthly_payment} />
                <Figure label="Total of payments" value={result.figures.total_of_payments} />
                <Figure label="Amount financed" value={result.figures.amount_financed} />
              </div>
              {check.isError && <ErrorState error={check.error} onRetry={() => void check.refetch()} compact />}

              <section aria-label="Warnings">
                <h3 className="mb-2 text-xs font-medium text-text">
                  Warnings ({result.warnings.length}) · {result.rules_checked} active rules checked
                </h3>
                {result.warnings.length === 0 ? (
                  <p className="rounded-md border border-dashed px-3 py-4 text-center text-xs text-text-muted">No active rule fires on this menu.</p>
                ) : (
                  <ul className="space-y-2">
                    {result.warnings.map((w) => (
                      <WarningCard key={w.rule_key} w={w} />
                    ))}
                  </ul>
                )}
              </section>

              <section aria-label="Draft menu" className="border-t pt-4">
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-xs font-medium text-text">Draft menu</h3>
                  <Button variant="ghost" size="sm" onClick={reset}>
                    Reset to the deal
                  </Button>
                </div>
                <MenuEditor form={form} recorded={result.recorded_disclosures} onChange={setForm} />
                {error && (
                  <p className="mt-2 text-xs text-sev-critical" role="alert">
                    {error}
                  </p>
                )}
              </section>
            </div>
            <div className="flex items-center justify-between gap-3 border-t px-4 py-3">
              <div className="space-y-1">
                <p className="text-xs leading-4 text-text-muted">
                  {result.warnings.length > 0
                    ? `${result.warnings.length} warning${result.warnings.length === 1 ? '' : 's'} on ${form.products.length ? form.products.map((p) => productName(p.product_type)).join(', ') : 'no add-ons'}`
                    : 'Clear to accept'}
                </p>
                {!canAccept && <NoPermissionNote action="add_finding_notes" />}
              </div>
              <Button onClick={onAccept} disabled={accept.isPending || error !== null || pending || !canAccept}>
                {accept.isPending && <LoaderCircle className="animate-spin" />}
                Accept terms
              </Button>
            </div>
          </>
        )}

        <Dialog open={overrideOpen} onOpenChange={(o) => !accept.isPending && setOverrideOpen(o)}>
          <DialogContent className="sm:max-w-md">
            <DialogHeader>
              <DialogTitle>Accept over a CARS Act warning?</DialogTitle>
              <DialogDescription>
                {result?.warnings.filter((w) => w.level === 'red').map((w) => `${w.title} (${w.section})`).join('; ')}. Give the reason for accepting
                anyway. It is logged as PRECHECK_OVERRIDDEN in the audit chain and shown in the evidence pack.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-1.5">
              <Label htmlFor="ps-override">Override reason</Label>
              <Textarea id="ps-override" rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="At least 10 characters" />
              <p className="text-xs text-text-muted">{reason.trim().length < MIN_REASON ? `${MIN_REASON - reason.trim().length} more characters needed` : 'Ready'}</p>
            </div>
            <DialogFooter>
              <Button variant="secondary" onClick={() => setOverrideOpen(false)} disabled={accept.isPending}>
                Cancel
              </Button>
              <Button onClick={() => accept.mutate(reason)} disabled={accept.isPending || reason.trim().length < MIN_REASON}>
                {accept.isPending && <LoaderCircle className="animate-spin" />}
                Accept with override
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </SheetContent>
    </Sheet>
  )
}
