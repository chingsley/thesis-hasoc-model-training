import type { ExplanationPayload } from '@/lib/types'
import { ExplanationPanel, methodTitle } from './ExplanationPanel'
import type { XaiMethod } from '@/lib/types'
import { cn } from '@/lib/utils'

interface ExplanationComparisonProps {
  explanation: ExplanationPayload
  /** Methods whose requests are still in flight — rendered as skeletons. */
  loadingMethods?: XaiMethod[]
  /**
   * Keep the method panels in one column at every width. For narrow containers such as the
   * Classify Posts result pane, where two columns would cut off the method names.
   */
  singleColumn?: boolean
  /** Plain view: number the methods ("Method 1: LIME") and leave out their hints. */
  numbered?: boolean
}

const methods: XaiMethod[] = ['lime', 'shap', 'attention_rollout', 'integrated_gradients']

function AttributionLegend() {
  return (
    <div className="flex flex-wrap items-center gap-3 text-[11px] text-[var(--hg-muted)]">
      <span className="inline-flex items-center gap-1.5">
        <span className="size-2.5 rounded-[2px] bg-[rgba(239,68,68,0.55)]" aria-hidden />
        Toward prediction
      </span>
      <span className="inline-flex items-center gap-1.5">
        <span className="size-2.5 rounded-[2px] bg-[rgba(59,130,246,0.55)]" aria-hidden />
        Against prediction
      </span>
    </div>
  )
}

function ExplanationSkeleton({ method, number }: { method: XaiMethod; number?: number }) {
  const title = methodTitle(method, number)
  return (
    <article className="flex min-h-[148px] flex-col overflow-hidden rounded-[4px] border border-[var(--hg-border)] bg-white">
      <header className="flex items-center justify-between gap-3 border-b border-[var(--hg-border)] px-4 py-2.5">
        <h4 className="text-sm font-semibold text-[var(--hg-ink)]">{title}</h4>
        <span className="text-[10px] font-medium tracking-wide text-[var(--hg-subtle)] uppercase">
          Computing
        </span>
      </header>
      <div className="space-y-2.5 px-4 py-3.5" aria-label={`${title} loading`}>
        <div className="h-3.5 w-full animate-pulse rounded bg-[var(--hg-canvas)]" />
        <div className="h-3.5 w-5/6 animate-pulse rounded bg-[var(--hg-canvas)]" />
        <div className="h-3.5 w-2/3 animate-pulse rounded bg-[var(--hg-canvas)]" />
      </div>
    </article>
  )
}

export function ExplanationComparison({
  explanation,
  loadingMethods = [],
  singleColumn = false,
  numbered = false,
}: ExplanationComparisonProps) {
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h3 className="text-[11px] font-semibold tracking-wide text-[var(--hg-muted)] uppercase">
          Method Comparison
        </h3>
        <AttributionLegend />
      </div>
      <div className={cn('grid grid-cols-1 gap-3', !singleColumn && 'xl:grid-cols-2')}>
        {methods.map((method, index) => {
          const number = numbered ? index + 1 : undefined
          return !explanation.methods[method] && loadingMethods.includes(method) ? (
            <ExplanationSkeleton key={method} method={method} number={number} />
          ) : (
            <ExplanationPanel
              key={method}
              method={method}
              number={number}
              explanation={explanation.methods[method]}
            />
          )
        })}
      </div>
    </section>
  )
}
