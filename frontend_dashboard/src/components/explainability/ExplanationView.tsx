import { useViewMode } from '@/lib/store/view-mode'
import { ConfidenceMeter } from './ConfidenceMeter'
import { ExplanationComparison } from './ExplanationComparison'
import { PlainExplanation } from './PlainExplanation'
import { CulturalContextPanel } from '@/components/cultural/CulturalContextPanel'
import type { ExplanationPayload, Label, Language, XaiMethod } from '@/lib/types'

interface ExplanationViewProps {
  text: string
  label: Label
  language: Language
  probabilities?: { normal: number; abuse: number; hate: number }
  explanation: ExplanationPayload
  loadingMethods: XaiMethod[]
  loading: boolean
}

/**
 * The explanation of one post in the view the user chose: the plain-language summary, or the
 * technical Explanation Confidence panel with the four method panels. Both end with the
 * cultural context notes for the words in the post.
 */
export function ExplanationView({
  text,
  label,
  language,
  probabilities,
  explanation,
  loadingMethods,
  loading,
}: ExplanationViewProps) {
  const viewMode = useViewMode()

  if (viewMode === 'plain') {
    return (
      <PlainExplanation
        text={text}
        label={label}
        language={language}
        probabilities={probabilities}
        explanation={explanation}
        loading={loading}
      />
    )
  }

  return (
    <div className="space-y-8">
      <ConfidenceMeter metrics={explanation.metrics} loading={loading} />
      <ExplanationComparison explanation={explanation} loadingMethods={loadingMethods} />
      <CulturalContextPanel
        text={text}
        language={language}
        variant="technical"
        explanation={explanation}
        explanationLoading={loading}
      />
    </div>
  )
}
