import { ChevronDown, LayoutGrid } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router'

import { MORE_TOOLS, isActive } from '@/app/nav'
import { useDealerParam } from '@/app/useDealerParam'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { cn } from '@/lib/utils'

/** Top-bar dropdown for the pages that are not in the sidebar (accuracy, time machine, conversation check, ...). */
export function MoreToolsMenu() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { search } = useDealerParam()
  const current = MORE_TOOLS.find((item) => isActive(item, pathname))

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className={cn(
            'flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[13px] whitespace-nowrap leading-[18px] font-medium outline-none transition-colors hover:bg-chrome-raised focus-visible:ring-2 focus-visible:ring-accent-teal',
            current ? 'bg-chrome-raised text-white' : 'text-chrome-text hover:text-white',
          )}
        >
          <LayoutGrid className={cn('size-4', current ? 'text-accent-teal' : 'text-chrome-muted')} aria-hidden="true" />
          <span className="hidden md:inline">{current ? current.label : 'More tools'}</span>
          <ChevronDown className="size-3.5 text-chrome-muted" aria-hidden="true" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel>More tools</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {MORE_TOOLS.map((item) => {
          const Icon = item.icon
          const active = item === current
          return (
            <DropdownMenuItem
              key={item.to}
              onSelect={() => navigate({ pathname: item.to, search })}
              aria-current={active ? 'page' : undefined}
              className={cn(active && 'font-medium')}
            >
              <Icon className={cn('size-4', active ? 'text-brand' : 'text-text-muted')} aria-hidden="true" />
              {item.label}
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
