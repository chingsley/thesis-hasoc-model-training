import { PLAIN_LABELS } from '@/lib/plain-language'
import type { Label } from '@/lib/types'

/** Info-icon content for a class tile: the class name and its definition (AfriHate guidelines). */
export function labelDefinitionInfo(label: Label) {
  const { name, definition } = PLAIN_LABELS[label]
  return {
    label: `${name}: ${definition}`,
    content: (
      <>
        <span className="font-semibold">{name}: </span>
        {definition}
      </>
    ),
  }
}
