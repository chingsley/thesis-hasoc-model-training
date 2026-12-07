import type { ReactNode } from 'react'
import { Info } from 'lucide-react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'

/**
 * The dashboard's one info icon, for every place that explains something on hover.
 *
 * It takes its size from the text it sits in: the button is one line of that text tall
 * (`1lh`) and the icon grows with the font size. Placed inside the text element, after the
 * words, it therefore sits centred on the line it shares with them, also when the text wraps.
 * In a flex row, align the row with `items-center` (one line) or `items-start` (wrapping text).
 */
export const INFO_TRIGGER_CLASS = cn(
  'inline-flex h-[1lh] w-[1lh] shrink-0 items-center justify-center align-top rounded-[4px]',
  'text-[var(--hg-muted)] transition-colors',
  'hover:text-[var(--hg-ink)] data-popup-open:text-[var(--hg-ink)]',
  'focus-visible:ring-2 focus-visible:ring-[var(--hg-brand)]/30 focus-visible:outline-none',
)

/** On a dark surface, such as the highlighted summary tile. */
export const INFO_TRIGGER_INVERTED_CLASS =
  'text-white/75 hover:text-white data-popup-open:text-white focus-visible:ring-white/50'

export function InfoIcon() {
  return <Info className="size-[calc(0.6em+6px)]" strokeWidth={2} aria-hidden />
}

export function InfoTip({
  label,
  children,
  inverted = false,
  side = 'top',
  className,
}: {
  /** Accessible name of the icon; include the explanation, since the tooltip is hover only. */
  label: string
  /** Tooltip text. */
  children: ReactNode
  inverted?: boolean
  side?: 'top' | 'bottom' | 'left' | 'right'
  className?: string
}) {
  return (
    <Tooltip>
      <TooltipTrigger
        delay={200}
        render={
          <button
            type="button"
            aria-label={label}
            className={cn(INFO_TRIGGER_CLASS, inverted && INFO_TRIGGER_INVERTED_CLASS, className)}
          />
        }
      >
        <InfoIcon />
      </TooltipTrigger>
      <TooltipContent
        side={side}
        className="block max-w-xs text-left text-xs leading-relaxed font-normal tracking-normal normal-case"
      >
        {children}
      </TooltipContent>
    </Tooltip>
  )
}
