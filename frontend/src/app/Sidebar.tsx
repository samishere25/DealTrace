import { CircleHelp, PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { Link, useLocation } from 'react-router'

import { NAV_GROUPS, SETTINGS_ITEM, isActive, type NavItem } from '@/app/nav'
import { useDealerParam } from '@/app/useDealerParam'
import { Wordmark } from '@/components/common/Wordmark'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'

interface SidebarProps {
  collapsed: boolean
  onToggle: () => void
  onOpenHelp: () => void
}

const ITEM_BASE =
  'relative flex h-7 w-full items-center gap-2.5 rounded-md px-3 text-[13px] leading-[18px] outline-none transition-colors duration-150 focus-visible:ring-2 focus-visible:ring-accent-teal'

function WithTooltip({ label, show, children }: { label: string; show: boolean; children: React.ReactElement }) {
  if (!show) return children
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  )
}

function SidebarLink({ item, active, collapsed, search }: { item: NavItem; active: boolean; collapsed: boolean; search: string }) {
  const Icon = item.icon
  return (
    <WithTooltip label={item.label} show={collapsed}>
      <Link
        to={{ pathname: item.to, search }}
        aria-current={active ? 'page' : undefined}
        aria-label={collapsed ? item.label : undefined}
        className={cn(ITEM_BASE, collapsed && 'justify-center px-0', active ? 'bg-chrome-raised font-medium text-white' : 'text-chrome-text hover:bg-chrome-raised hover:text-white')}
      >
        {active && <span className="absolute inset-y-1.5 left-0 w-0.5 rounded-full bg-accent-teal" aria-hidden="true" />}
        <Icon className={cn('size-4 shrink-0', active ? 'text-accent-teal' : 'text-chrome-muted')} aria-hidden="true" />
        {!collapsed && <span className="truncate">{item.label}</span>}
      </Link>
    </WithTooltip>
  )
}

function SidebarButton({
  label,
  icon: Icon,
  collapsed,
  onClick,
}: {
  label: string
  icon: NavItem['icon']
  collapsed: boolean
  onClick: () => void
}) {
  return (
    <WithTooltip label={label} show={collapsed}>
      <button
        type="button"
        onClick={onClick}
        aria-label={collapsed ? label : undefined}
        className={cn(ITEM_BASE, collapsed && 'justify-center px-0', 'text-chrome-text hover:bg-chrome-raised hover:text-white')}
      >
        <Icon className="size-4 shrink-0 text-chrome-muted" aria-hidden="true" />
        {!collapsed && <span className="truncate">{label}</span>}
      </button>
    </WithTooltip>
  )
}

export function Sidebar({ collapsed, onToggle, onOpenHelp }: SidebarProps) {
  const { pathname } = useLocation()
  const { search } = useDealerParam()

  return (
    <aside
      aria-label="Primary"
      className={cn('flex h-full shrink-0 flex-col border-r border-chrome-border bg-chrome transition-[width] duration-200 ease-out', collapsed ? 'w-14' : 'w-60')}
    >
      <div className="flex h-12 shrink-0 items-center border-b border-chrome-border px-4">
        <Link to={{ pathname: '/', search }} className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-accent-teal" aria-label="DealTrace dashboard">
          <Wordmark markOnly={collapsed} tone="onDark" />
        </Link>
      </div>

      <nav aria-label="Main" className="flex-1 overflow-y-auto overflow-x-hidden px-2 pb-3">
        {NAV_GROUPS.map((group, gi) => (
          <div key={group.label} className={cn(gi === 0 ? 'pt-3' : collapsed ? 'pt-2' : 'pt-3')}>
            {collapsed ? (
              gi > 0 && <div className="mx-3 mb-2 border-t border-chrome-border" role="presentation" />
            ) : (
              // The first group (Dashboard alone) needs no heading; leaving it out keeps every item on a 720px screen.
              gi > 0 && <p className="px-3 pb-1 text-[11px] leading-4 font-medium tracking-wide text-chrome-muted">{group.label}</p>
            )}
            <ul className="space-y-0.5">
              {group.items.map((item) => (
                <li key={item.to}>
                  <SidebarLink item={item} active={isActive(item, pathname)} collapsed={collapsed} search={search} />
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>

      <div className="shrink-0 space-y-0.5 border-t border-chrome-border p-2">
        <SidebarLink item={SETTINGS_ITEM} active={isActive(SETTINGS_ITEM, pathname)} collapsed={collapsed} search={search} />
        <SidebarButton label="Help" icon={CircleHelp} collapsed={collapsed} onClick={onOpenHelp} />
        <SidebarButton
          label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          icon={collapsed ? PanelLeftOpen : PanelLeftClose}
          collapsed={collapsed}
          onClick={onToggle}
        />
      </div>
    </aside>
  )
}
