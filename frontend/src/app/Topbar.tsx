import { Building2, Search } from 'lucide-react'

import { MoreToolsMenu } from '@/app/MoreToolsMenu'
import { NotificationsMenu } from '@/app/NotificationsMenu'
import { RooftopSwitcher } from '@/app/RooftopSwitcher'
import { UserMenu } from '@/app/UserMenu'
import { PALETTE_KEY_LABEL } from '@/app/platform'
import { useAskDealTrace } from '@/features/agent/askContext'
import { AskDealTraceButton } from '@/features/agent/components/AskDealTrace'

export function Topbar({ onOpenPalette }: { onOpenPalette: () => void }) {
  const askDealTrace = useAskDealTrace()
  return (
    <div className="flex h-12 shrink-0 items-center gap-3 border-b border-chrome-border bg-chrome px-4">
      <RooftopSwitcher />
      <button
        type="button"
        onClick={onOpenPalette}
        aria-label="Search deals, findings and rules"
        aria-keyshortcuts="Control+K Meta+K"
        className="flex h-8 w-full max-w-[460px] items-center gap-2 rounded-md bg-surface px-3 text-[13px] leading-[18px] text-text-muted transition-colors outline-none hover:bg-app focus-visible:ring-2 focus-visible:ring-accent-teal"
      >
        <Search className="size-4 shrink-0" aria-hidden="true" />
        <span className="flex-1 truncate text-left">Search deals, findings, rules</span>
        <kbd className="rounded-md border bg-app px-1.5 py-0.5 font-mono text-[11px] leading-none">{PALETTE_KEY_LABEL}</kbd>
      </button>
      <div className="ml-auto flex items-center gap-2">
        <MoreToolsMenu />
        <AskDealTraceButton onClick={() => askDealTrace.setOpen(true)} />
        <NotificationsMenu />
        <div className="mx-1 h-6 w-px bg-chrome-border" role="presentation" />
        <span className="hidden items-center gap-2 text-[13px] leading-[18px] font-medium text-white lg:flex">
          <Building2 className="size-4 text-chrome-muted" aria-hidden="true" />
          Harborline Auto Group
        </span>
        <UserMenu />
      </div>
    </div>
  )
}
