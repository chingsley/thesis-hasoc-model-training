import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import {
  EXPLANATION_STATUS_LABEL,
  explanationStatusBadgeClass,
} from '@/lib/explanation-status';

export function ExplanationStatusBadge({ passing }: { passing: boolean; }) {
  return (
    <strong className={explanationStatusBadgeClass(passing)}>
      {passing ? (
        <CheckCircle2 className="size-3.5 shrink-0 text-emerald-600" aria-hidden />
      ) : (
        <AlertTriangle
          className="size-3.5 shrink-0 fill-[var(--hg-caution-bg)] stroke-[var(--hg-caution-border)]"
          strokeWidth={2.25}
          aria-hidden
        />
      )}
      {EXPLANATION_STATUS_LABEL[passing ? 'passing' : 'needs_review']}
    </strong>
  );
}