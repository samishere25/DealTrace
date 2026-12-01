import { cn } from '@/lib/utils'

interface WordmarkProps {
  /** Show only the square mark (collapsed sidebar). */
  markOnly?: boolean
  /** "onDark" for the charcoal app chrome: teal mark and light text. */
  tone?: 'default' | 'onDark'
  className?: string
}

/** DealTrace wordmark: a square with a "D" stroke, then the name. No gradient, no illustration. */
export function Wordmark({ markOnly = false, tone = 'default', className }: WordmarkProps) {
  const onDark = tone === 'onDark'
  return (
    <span className={cn('inline-flex items-center gap-2', className)}>
      <span className={cn('grid size-6 shrink-0 place-items-center rounded-md', onDark ? 'bg-accent-teal' : 'bg-brand')} aria-hidden="true">
        <svg viewBox="0 0 32 32" className="size-4" fill="none">
          <path d="M9 8h7a8 8 0 0 1 0 16H9z" stroke={onDark ? '#1b2027' : '#fff'} strokeWidth="3.5" strokeLinejoin="round" />
        </svg>
      </span>
      {markOnly ? (
        <span className="sr-only">DealTrace</span>
      ) : (
        <span className={cn('text-[15px] leading-6 font-semibold tracking-tight', onDark ? 'text-white' : 'text-text')}>
          Deal<span className={onDark ? 'text-accent-teal' : 'text-brand'}>Trace</span>
        </span>
      )}
    </span>
  )
}
