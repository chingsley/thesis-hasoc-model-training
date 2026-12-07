import type { ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { SectionTitle } from '@/components/ui/data-source-badge'
import { ViewModeToggle } from '@/components/ui/view-mode-toggle'
import { routeSupportsViewMode } from '@/lib/store/view-mode'
import { cn } from '@/lib/utils'

/**
 * Top-of-page heading row: title and, on routes that differ by view mode, the Plain/Technical toggle.
 */
export function PageHeader({
  children,
  description,
  actions,
  className,
  pageTitle = true,
}: {
  children: ReactNode
  description?: ReactNode
  actions?: ReactNode
  className?: string
  pageTitle?: boolean
}) {
  const { pathname } = useLocation()
  const showViewModeToggle = routeSupportsViewMode(pathname)

  return (
    <div className={cn('flex flex-wrap items-start justify-between gap-4', className)}>
      <SectionTitle description={description} pageTitle={pageTitle}>
        {children}
      </SectionTitle>
      {(showViewModeToggle || actions) && (
        <div className="mt-1.5 flex shrink-0 flex-wrap items-center gap-3">
          {showViewModeToggle ? <ViewModeToggle /> : null}
          {actions}
        </div>
      )}
    </div>
  )
}