import {
  Bot,
  Car,
  ChartScatter,
  DatabaseZap,
  FileCheck2,
  FlaskConical,
  History,
  Inbox,
  LayoutDashboard,
  ListChecks,
  Mic,
  Scale,
  ScrollText,
  Settings,
  Target,
  type LucideIcon,
} from 'lucide-react'

export interface NavItem {
  label: string
  to: string
  icon: LucideIcon
  /** Path prefixes that keep this item highlighted (a finding belongs to the review queue). */
  match: string[]
}

export interface NavGroup {
  label: string
  items: NavItem[]
}

export const NAV_GROUPS: NavGroup[] = [
  { label: 'Overview', items: [{ label: 'Dashboard', to: '/', icon: LayoutDashboard, match: ['/'] }] },
  {
    label: 'Review',
    items: [
      { label: 'Review queue', to: '/queue', icon: ListChecks, match: ['/queue', '/findings'] },
      { label: 'Deals', to: '/deals', icon: Car, match: ['/deals'] },
    ],
  },
  {
    label: 'Compliance',
    items: [
      { label: 'Rules', to: '/rules', icon: Scale, match: ['/rules'] },
      { label: 'Regulatory inbox', to: '/inbox', icon: Inbox, match: ['/inbox'] },
      { label: 'Audit log', to: '/audit', icon: ScrollText, match: ['/audit'] },
      { label: 'Verify pack', to: '/evidence/verify', icon: FileCheck2, match: ['/evidence'] },
    ],
  },
  {
    label: 'Insights',
    items: [
      { label: 'Pricing dispersion', to: '/insights/pricing', icon: ChartScatter, match: ['/insights/pricing'] },
    ],
  },
  {
    label: 'Tools',
    items: [
      { label: 'Live sandbox', to: '/tools/sandbox', icon: FlaskConical, match: ['/tools/sandbox'] },
    ],
  },
]

/** Less frequent pages: opened from the "More tools" dropdown in the top bar instead of the sidebar. */
export const MORE_TOOLS: NavItem[] = [
  { label: 'Accuracy', to: '/insights/accuracy', icon: Target, match: ['/insights/accuracy'] },
  { label: 'Law time machine', to: '/tools/time-machine', icon: History, match: ['/tools/time-machine'] },
  { label: 'Conversation check', to: '/tools/conversation', icon: Mic, match: ['/tools/conversation'] },
  { label: 'Agent guardrail', to: '/tools/agent-guard', icon: Bot, match: ['/tools/agent-guard'] },
  { label: 'Synthetic data', to: '/tools/synthetic', icon: DatabaseZap, match: ['/tools/synthetic'] },
]

export const SETTINGS_ITEM: NavItem = { label: 'Settings', to: '/settings', icon: Settings, match: ['/settings'] }

export function isActive(item: NavItem, pathname: string): boolean {
  if (item.to === '/') return pathname === '/'
  return item.match.some((p) => pathname === p || pathname.startsWith(`${p}/`))
}
