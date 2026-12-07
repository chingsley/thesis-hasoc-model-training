import { InfoTip } from '@/components/ui/info-tip'

/**
 * Info icon beside a plain-language heading; on hover, names the matching Technical-view label.
 */
export function TechnicalName({ children, className }: { children: string; className?: string }) {
  return (
    <InfoTip label={`Technical view name: ${children}`} className={className}>
      In the Technical view: <span className="font-semibold">{children}</span>
    </InfoTip>
  )
}
