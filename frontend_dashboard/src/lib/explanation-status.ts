import { cn } from '@/lib/utils'
import type { ExplanationPayload } from './types'

/**
 * Caution-sign palette for “Needs review” (mirrors `--hg-caution-*` in styles/themes.css).
 * Change the CSS variables to try other colors app-wide.
 */
export const HG_CAUTION_BG = '#fcd12a'
export const HG_CAUTION_BORDER = '#000000'
export const HG_CAUTION_TEXT = '#000000'

/** Targets shared by the Explanation Confidence panel and the plain-language view. */
export const AGREEMENT_TARGET = 0.5
export const FIDELITY_TARGET = 0.4
export const STABILITY_TARGET = 0.7

export type ExplanationStatus = 'passing' | 'needs_review' | 'pending'

/**
 * "Passing" when the methods agree on the key words and removing those words changes the
 * model's answer; "Needs review" when either is below target; "pending" until both are known.
 */
export function explanationStatus(metrics: ExplanationPayload['metrics']): ExplanationStatus {
  const agreement = metrics.cross_method_agreement_mean
  const fidelity = metrics.lime_faithfulness_aopc_proxy
  if (agreement === undefined || fidelity === undefined) return 'pending'
  return agreement >= AGREEMENT_TARGET && fidelity >= FIDELITY_TARGET ? 'passing' : 'needs_review'
}

export const EXPLANATION_STATUS_LABEL: Record<Exclude<ExplanationStatus, 'pending'>, string> = {
  passing: 'Passing',
  needs_review: 'Needs review',
}

export function explanationStatusBadgeClass(passing: boolean): string {
  return cn(
    'inline-flex items-center gap-1.5 rounded-[4px] px-2 py-0.5 text-[11px] font-semibold',
    passing
      ? 'bg-emerald-50 text-emerald-700'
      : 'border border-[var(--hg-caution-border)] bg-[var(--hg-caution-bg)] text-[var(--hg-caution-text)]',
  )
}
