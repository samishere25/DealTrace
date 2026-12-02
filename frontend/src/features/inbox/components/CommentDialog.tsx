import { LoaderCircle } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

export interface CommentRequest {
  title: string
  description: string
  confirmLabel: string
  /** A comment of at least 3 characters is required (reject, request changes, retirements). */
  required: boolean
  onConfirm: (comment: string) => void
}

/** Asks for the comment that goes with a reviewer decision; the comment is saved with it in the audit log. */
export function CommentDialog({ request, pending, onClose }: { request: CommentRequest | null; pending: boolean; onClose: () => void }) {
  const [comment, setComment] = useState('')
  const [showError, setShowError] = useState(false)
  const invalid = showError && request?.required === true && comment.trim().length < 3

  function close() {
    if (pending) return
    setComment('')
    setShowError(false)
    onClose()
  }

  function submit() {
    if (!request) return
    if (request.required && comment.trim().length < 3) {
      setShowError(true)
      return
    }
    request.onConfirm(comment.trim())
    setComment('')
    setShowError(false)
  }

  return (
    <Dialog open={request !== null} onOpenChange={(open) => !open && close()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{request?.title}</DialogTitle>
          <DialogDescription>{request?.description}</DialogDescription>
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="inbox-comment">{request?.required ? 'Comment' : 'Note (optional)'}</Label>
          <Textarea
            id="inbox-comment"
            value={comment}
            rows={4}
            maxLength={1000}
            aria-invalid={invalid}
            aria-describedby={invalid ? 'inbox-comment-error' : undefined}
            onChange={(e) => setComment(e.target.value)}
            className={cn('resize-none text-[13px]', invalid && 'border-sev-critical')}
            autoFocus
          />
          {invalid ? (
            <p id="inbox-comment-error" role="alert" className="text-xs leading-4 text-sev-critical">
              Write a comment of at least 3 characters.
            </p>
          ) : (
            <p className="text-xs leading-4 text-text-muted">Saved in the audit log with your name and the time.</p>
          )}
        </div>
        <DialogFooter>
          <Button variant="secondary" size="sm" disabled={pending} onClick={close}>
            Cancel
          </Button>
          <Button size="sm" disabled={pending} onClick={submit}>
            {pending && <LoaderCircle className="animate-spin" />}
            {request?.confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
