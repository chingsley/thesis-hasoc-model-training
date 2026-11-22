import type { Label } from './types'
import { LABEL_ORDER } from './plain-language'

/** What happened to the test posts that truly carry one label. */
export interface OutcomeRow {
  actual: Label
  total: number
  correct: number
  /** One entry per predicted label, in LABEL_ORDER; counts add up to total. */
  segments: { predicted: Label; count: number; correct: boolean }[]
}

/** Rows of the confusion matrix (actual label → predicted labels), in Normal, Abuse, Hate order. */
export function outcomeRows(matrix: number[][]): OutcomeRow[] {
  return LABEL_ORDER.map((actual, i) => {
    const row = matrix[i] ?? []
    const segments = LABEL_ORDER.map((predicted, j) => ({
      predicted,
      count: row[j] ?? 0,
      correct: i === j,
    }))
    return {
      actual,
      total: segments.reduce((sum, segment) => sum + segment.count, 0),
      correct: row[i] ?? 0,
      segments,
    }
  })
}
