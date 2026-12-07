import type { ReactNode, RefObject } from 'react'
import { Dialog as DialogPrimitive } from '@base-ui/react/dialog'
import { X } from 'lucide-react'
import { cn } from '@/lib/utils'

/**
 * Right slide-over for forms, with the look of the relabel sheet (RelabelSheet). Confirmations
 * and one-time reveals stay in the centred Dialog. Built on the Base UI dialog, so focus stays
 * inside the sheet and Escape closes an open select before it closes the sheet.
 */
export function SideSheet({
  open,
  onClose,
  busy = false,
  initialFocus,
  children,
}: {
  open: boolean
  onClose: () => void
  /** While true (e.g. saving), the sheet cannot be closed. */
  busy?: boolean
  /** The field to focus when the sheet opens; by default the first focusable element. */
  initialFocus?: RefObject<HTMLElement | null>
  children: ReactNode
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={(next) => !next && !busy && onClose()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Backdrop className="fixed inset-0 z-50 bg-[var(--hg-ink)]/25 backdrop-blur-[1px] transition-opacity duration-300 data-[ending-style]:opacity-0 data-[starting-style]:opacity-0" />
        <DialogPrimitive.Popup
          initialFocus={initialFocus}
          className="fixed top-0 right-0 z-50 flex h-full w-full max-w-md flex-col border-l border-[var(--hg-border)] bg-white shadow-[var(--hg-shadow)] outline-none transition-transform duration-300 ease-out data-[ending-style]:translate-x-full data-[starting-style]:translate-x-full"
        >
          {children}
        </DialogPrimitive.Popup>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}

export function SideSheetHeader({
  title,
  description,
  closeDisabled = false,
}: {
  title: ReactNode
  description?: ReactNode
  closeDisabled?: boolean
}) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-[var(--hg-border)] px-6 py-5">
      <div className="min-w-0 space-y-1">
        <DialogPrimitive.Title className="text-xl font-semibold tracking-tight text-[var(--hg-ink)]">
          {title}
        </DialogPrimitive.Title>
        {description ? (
          <DialogPrimitive.Description className="text-sm leading-snug text-[var(--hg-muted)]">
            {description}
          </DialogPrimitive.Description>
        ) : null}
      </div>
      <DialogPrimitive.Close
        disabled={closeDisabled}
        aria-label="Close"
        className="inline-flex size-8 shrink-0 items-center justify-center rounded-[4px] text-[var(--hg-muted)] transition-colors hover:bg-[var(--hg-canvas)] hover:text-[var(--hg-ink)] focus-visible:ring-2 focus-visible:ring-[var(--hg-brand)]/30 focus-visible:outline-none disabled:opacity-50"
      >
        <X className="size-4" />
      </DialogPrimitive.Close>
    </div>
  )
}

/** Scrolling middle of the sheet; holds one or more SideSheetSection. */
export function SideSheetBody({ children }: { children: ReactNode }) {
  return <div className="flex-1 overflow-auto">{children}</div>
}

/** A block of the sheet body with an optional small uppercase heading, as in the relabel sheet. */
export function SideSheetSection({
  heading,
  className,
  children,
}: {
  heading?: string
  className?: string
  children: ReactNode
}) {
  return (
    <section className={cn('space-y-3 border-b border-[var(--hg-border)] px-6 py-5', className)}>
      {heading ? (
        <h3 className="text-[11px] font-semibold tracking-wide text-[var(--hg-muted)] uppercase">
          {heading}
        </h3>
      ) : null}
      {children}
    </section>
  )
}

export function SideSheetFooter({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center justify-end gap-2 border-t border-[var(--hg-border)] bg-white px-6 py-4">
      {children}
    </div>
  )
}

/** Footer button classes of the relabel sheet. */
export const SIDE_SHEET_CANCEL_CLASS =
  'h-9 rounded-[4px] border-[var(--hg-border)] px-4 text-[var(--hg-ink)] hover:bg-[var(--hg-canvas)]'
export const SIDE_SHEET_SUBMIT_CLASS =
  'h-9 rounded-[4px] bg-[var(--hg-accent-surface)] px-4 text-white hover:bg-[var(--hg-accent-surface-hover)]'
