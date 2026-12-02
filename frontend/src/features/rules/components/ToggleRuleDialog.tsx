import { LoaderCircle } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

interface ToggleRuleDialogProps {
  /** The rule and the state it is switching to; null keeps the dialog closed. */
  change: { id: string; enabled: boolean } | null
  pending: boolean
  onConfirm: (reason: string) => void
  onClose: () => void
}

/**
 * Pausing or resuming a rule applies to Harborline Auto Group only and needs a reason; the reason goes into the
 * audit log with your name and the time.
 */
export function ToggleRuleDialog({ change, pending, onConfirm, onClose }: ToggleRuleDialogProps) {
  const [reason, setReason] = useState('')
  const [showError, setShowError] = useState(false)
  const invalid = showError && reason.trim().length < 3
  const verb = change?.enabled ? 'Resume' : 'Pause'

  function close() {
    if (pending) return
    setReason('')
    setShowError(false)
    onClose()
  }

  function submit() {
    if (reason.trim().length < 3) {
      setShowError(true)
      return
    }
    onConfirm(reason.trim())
    setReason('')
    setShowError(false)
  }

  return (
    <Dialog open={change !== null} onOpenChange={(open) => !open && close()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>
            {verb} {change?.id}
          </DialogTitle>
          <DialogDescription>
            {change?.enabled
              ? 'The rule runs again on new and changed deals for your dealer group.'
              : 'The rule stops running for your dealer group until it is resumed. Open findings stay as they are.'}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="rule-toggle-reason">Reason</Label>
          <Textarea
            id="rule-toggle-reason"
            value={reason}
            rows={3}
            maxLength={500}
            placeholder={change?.enabled ? 'Why is the rule needed again?' : 'Why should the rule stop running?'}
            aria-invalid={invalid}
            aria-describedby={invalid ? 'rule-toggle-reason-error' : undefined}
            onChange={(e) => setReason(e.target.value)}
            className={cn('resize-none text-[13px]', invalid && 'border-sev-critical')}
            autoFocus
          />
          {invalid ? (
            <p id="rule-toggle-reason-error" role="alert" className="text-xs leading-4 text-sev-critical">
              Give a reason of at least 3 characters.
            </p>
          ) : (
            <p className="text-xs leading-4 text-text-muted">The reason is saved in the audit log with your name and the time.</p>
          )}
        </div>
        <DialogFooter>
          <Button variant="secondary" size="sm" disabled={pending} onClick={close}>
            Cancel
          </Button>
          <Button size="sm" disabled={pending} onClick={submit}>
            {pending && <LoaderCircle className="animate-spin" />}
            {verb} rule
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
