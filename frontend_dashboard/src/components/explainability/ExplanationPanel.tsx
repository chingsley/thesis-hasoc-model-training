import type { ReactNode } from 'react'
import type { TokenExplanation, LimeExplanation, XaiMethod } from '@/lib/types'
import { ToxicTextHighlighter } from './ToxicTextHighlighter'

interface ExplanationPanelProps {
  method: XaiMethod
  explanation: TokenExplanation | LimeExplanation | { method: string; error: string } | undefined
  /** Plain view: the method's number in the comparison ("Method 1: LIME"), without the hint. */
  number?: number
}

const methodLabels: Record<XaiMethod, string> = {
  lime: 'LIME',
  shap: 'SHAP',
  attention_rollout: 'Attention Rollout',
  integrated_gradients: 'Integrated Gradients',
}

const methodMeta: Record<XaiMethod, { hint: string }> = {
  lime: {
    hint: 'Feature weights',
  },
  shap: {
    hint: 'Token attribution',
  },
  attention_rollout: {
    hint: 'Attention flow',
  },
  integrated_gradients: {
    hint: 'Gradient path',
  },
}

/** "Method 1: LIME" in the plain view; the method name alone in the technical view. */
export function methodTitle(method: XaiMethod, number?: number): string {
  return number ? `Method ${number}: ${methodLabels[method]}` : methodLabels[method]
}

function PanelShell({
  method,
  number,
  children,
}: {
  method: XaiMethod
  number?: number
  children: ReactNode
}) {
  const meta = methodMeta[method]
  return (
    <article className="flex min-h-[148px] flex-col overflow-hidden rounded-[4px] border border-[var(--hg-border)] bg-white">
      <header className="flex items-center justify-between gap-3 border-b border-[var(--hg-border)] px-4 py-2.5">
        <h4 className="truncate text-sm font-semibold text-[var(--hg-ink)]">
          {methodTitle(method, number)}
        </h4>
        {number ? null : (
          <span className="shrink-0 text-[10px] font-medium tracking-wide text-[var(--hg-subtle)] uppercase">
            {meta.hint}
          </span>
        )}
      </header>
      <div className="min-w-0 flex-1 px-4 py-3.5">{children}</div>
    </article>
  )
}

export function ExplanationPanel({ method, explanation, number }: ExplanationPanelProps) {
  if (!explanation) {
    return (
      <PanelShell method={method} number={number}>
        <p className="text-xs text-[var(--hg-muted)]">No explanation available</p>
      </PanelShell>
    )
  }

  if ('error' in explanation) {
    return (
      <PanelShell method={method} number={number}>
        <p className="text-xs leading-relaxed text-[var(--hg-secondary)]">{explanation.error}</p>
      </PanelShell>
    )
  }

  const rawScores: unknown[] = (explanation as LimeExplanation).scores ?? []

  let tokens: string[] = []
  let scores: { token: string; score: number }[] = []
  let asFeatures = false

  if (rawScores.length > 0 && Array.isArray(rawScores[0])) {
    // LIME as_list(): unordered (token, weight) pairs — not a full token sequence.
    asFeatures = true
    tokens = (rawScores as [string, number][]).map((s) => s[0])
    scores = (rawScores as [string, number][]).map(([t, s]) => ({ token: t, score: s }))
  } else {
    const objScores = rawScores as { token: string; score: number }[]
    scores = objScores
    tokens = 'tokens' in explanation ? explanation.tokens : objScores.map((s) => s.token)
  }

  return (
    <PanelShell method={method} number={number}>
      <ToxicTextHighlighter tokens={tokens} scores={scores} asFeatures={asFeatures} />
    </PanelShell>
  )
}
