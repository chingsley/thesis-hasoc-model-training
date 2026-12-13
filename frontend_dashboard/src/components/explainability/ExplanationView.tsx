import { useViewMode } from '@/lib/store/view-mode'
import { ConfidenceMeter } from './ConfidenceMeter'
import { ExplanationComparison } from './ExplanationComparison'
import { CulturalContextPanel } from '@/components/cultural/CulturalContextPanel'
import type { ExplanationPayload, Language, XaiMethod } from '@/lib/types'

interface ExplanationViewProps {
  text: string
  language: Language
  explanation: ExplanationPayload
  loadingMethods: XaiMethod[]
  loading: boolean
  /** Keep the method panels in one column, for narrow panes such as the Classify Posts result. */
  singleColumn?: boolean
}

/**
 * The explanation of one post on the Explainability page and in Classify Posts: the four method panels, the
 * Explanation Confidence panel and the cultural context notes for the words in the post. The
 * plain view uses the same layout, with the methods numbered and the confidence values written
 * as sentences.
 */
export function ExplanationView({
  text,
  language,
  explanation,
  loadingMethods,
  loading,
  singleColumn = false,
}: ExplanationViewProps) {
  const plain = useViewMode() === 'plain'
  return (
    <div className="space-y-8">
      <ExplanationComparison
        explanation={explanation}
        loadingMethods={loadingMethods}
        numbered={plain}
        singleColumn={singleColumn}
      />
      <ConfidenceMeter metrics={explanation.metrics} loading={loading} summary={plain} />
      <CulturalContextPanel
        text={text}
        language={language}
        variant="brief"
      />
    </div>
  )
}
