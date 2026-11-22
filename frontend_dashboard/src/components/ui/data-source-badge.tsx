import type { ReactNode } from 'react'
import { isValidElement, useLayoutEffect, useRef } from 'react'
import { Badge } from '@/components/ui/badge'
import { USE_MOCK } from '@/lib/api/config'
import { useActiveModel } from '@/hooks/use-active-model'
import { useAuthStore } from '@/lib/store/auth'
import { usePageTitleStore } from '@/lib/store/page-title'
import { TechnicalName } from '@/components/ui/technical-name'
import { cn } from '@/lib/utils'

export function DataSourceBadge({ className }: { className?: string }) {
  if (!USE_MOCK) return null
  return (
    <Badge
      variant="outline"
      className={cn(
        'border-amber-500/50 bg-amber-500/10 font-mono text-[10px] tracking-wide text-amber-700 uppercase dark:text-amber-400',
        className,
      )}
    >
      mock
    </Badge>
  )
}

export function OpenAiModerationHeaderChip({ className }: { className?: string }) {
  const { useOpenAiModeration, openaiModerationModel } = useActiveModel()
  if (USE_MOCK || !useOpenAiModeration) return null
  const model = openaiModerationModel ?? 'omni-moderation'
  return (
    <span
      role="status"
      title={`Classify Posts uses OpenAI Moderation (${model}), not Afro-XLMR`}
      className={cn(
        'inline-flex h-8 max-w-[11rem] shrink-0 items-center truncate rounded-[4px] border border-sky-500/40 bg-sky-500/8 px-2.5 text-xs font-medium text-sky-900',
        className,
      )}
    >
      OpenAI Moderation
    </span>
  )
}

export function ModelSetBadge({ className }: { className?: string }) {
  const { modelSet, isLive } = useActiveModel()
  const isPlatformAdmin = useAuthStore((s) => s.user?.is_platform_admin ?? false)
  if (USE_MOCK || !isLive || !modelSet || !isPlatformAdmin) return null
  const isMerged = modelSet === 'merged'
  return (
    <Badge
      variant="outline"
      className={cn(
        'font-mono text-[10px] tracking-wide uppercase',
        isMerged
          ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
          : 'border-[var(--hg-brand)]/40 bg-[var(--hg-brand)]/10 text-[var(--hg-accent-surface)]',
        className,
      )}
      title={
        isMerged
          ? 'Backend is serving merged-dataset models (HF_MODEL_SET=merged)'
          : 'Backend is serving original-dataset models (HF_MODEL_SET=original)'
      }
    >
      {isMerged ? 'merged' : 'original'}
    </Badge>
  )
}

function nodeText(node: ReactNode): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(nodeText).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) return nodeText(node.props.children)
  return ''
}

export function SectionTitle({
  children,
  className,
  description,
  size = 'lg',
  inverted = false,
  /** When true (default for size=lg), syncs this heading with the header title chip. */
  pageTitle,
  /** Plain view: info icon next to the title shows this Technical-view name on hover. */
  technicalName,
  headingLevel = 'h2',
}: {
  children: ReactNode
  className?: string
  description?: ReactNode
  size?: 'lg' | 'md'
  inverted?: boolean
  pageTitle?: boolean
  technicalName?: string
  headingLevel?: 'h2' | 'h3'
}) {
  const headingRef = useRef<HTMLHeadingElement>(null)
  const Heading = headingLevel === 'h3' ? 'h3' : 'h2'
  const setPageTitle = usePageTitleStore((s) => s.setPageTitle)
  const trackAsPageTitle = pageTitle ?? size === 'lg'

  useLayoutEffect(() => {
    if (!trackAsPageTitle) return
    const el = headingRef.current
    if (!el) return
    setPageTitle(el, nodeText(children).trim())
    return () => {
      if (usePageTitleStore.getState().titleEl === el) setPageTitle(null)
    }
  }, [trackAsPageTitle, setPageTitle, children])

  return (
    <div className={cn('min-w-0 space-y-1', className)}>
      <div className="flex flex-wrap items-center gap-2">
        <Heading
          ref={headingRef}
          data-page-title={trackAsPageTitle ? '' : undefined}
          className={cn(
            'inline-flex flex-wrap items-center gap-x-1.5 gap-y-1 font-semibold tracking-tight',
            size === 'lg' ? 'text-[32px] leading-tight' : 'text-[24px] leading-tight',
            inverted ? 'text-white' : 'text-[var(--hg-ink)]',
          )}
        >
          {children}
          {technicalName ? <TechnicalName>{technicalName}</TechnicalName> : null}
        </Heading>
        <DataSourceBadge />
      </div>
      {description ? (
        <p className={cn('text-sm', inverted ? 'text-white/90' : 'text-[var(--hg-muted)]')}>
          {description}
        </p>
      ) : null}
    </div>
  )
}
