import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { Loader2 } from 'lucide-react'
import { useCulturalMatches } from '@/hooks/use-cultural-context'
import {
  NOTES_DISCLAIMER,
  NOT_REVIEWED_TAG,
  groupMatches,
  type NoteInPost,
} from '@/lib/cultural-context'
import { cn } from '@/lib/utils'
import type { Language } from '@/lib/types'

interface CulturalContextPanelProps {
  /** The post exactly as shown; the notes are matched against this text. */
  text: string
  language: Language
  /**
   * brief: below the explanation on Explainability and Classify Posts, in both views ·
   * compact: short list for the Review & Report side panel (renders nothing without a note).
   */
  variant: 'brief' | 'compact'
  className?: string
}

const HEADING_CLASS = 'text-[11px] font-semibold tracking-wide text-[var(--hg-muted)] uppercase'

function writtenAs(note: NoteInPost): string | null {
  // A difference of capital letters only is not worth pointing out.
  const canonical = note.match.term.normalize('NFC').toLowerCase()
  const different = note.spellings.filter(
    (spelling) => spelling.normalize('NFC').toLowerCase() !== canonical,
  )
  if (different.length === 0) return null
  return different.map((spelling) => `“${spelling}”`).join(', ')
}

/** One note: the term (and its spelling in the post, when different) over its meaning. */
function NoteCard({ note }: { note: NoteInPost }) {
  const { match } = note
  const written = writtenAs(note)
  return (
    <li className="space-y-1 rounded-[4px] border border-[var(--hg-border)] bg-white p-3.5">
      <p className="text-[15px] font-semibold break-words text-[var(--hg-ink)]">
        {match.term}
        {written ? (
          <span className="ml-2 text-xs font-normal text-[var(--hg-muted)]">
            (written here as {written})
          </span>
        ) : null}
      </p>
      <p className="text-sm leading-relaxed break-words text-[var(--hg-ink)]">
        {match.literal_meaning}
      </p>
    </li>
  )
}

/**
 * Cultural context for one post: the notes for the culturally specific words found in it. The
 * notes explain words and never judge the post. Suggestions from users are held and never
 * appear here.
 */
export function CulturalContextPanel({ text, language, variant, className }: CulturalContextPanelProps) {
  const { data: matches, isLoading, isError } = useCulturalMatches(text, language)
  const notes = useMemo(() => groupMatches(matches ?? []), [matches])

  if (variant === 'compact') {
    if (notes.length === 0) return null
    return (
      <section className={cn('space-y-3', className)}>
        <h3 className={HEADING_CLASS}>Cultural context</h3>
        <ul className="space-y-2">
          {notes.map((note) => (
            <li
              key={note.match.term_id}
              className="rounded-[4px] border border-[var(--hg-border)] bg-white p-3 text-sm"
            >
              <p className="font-semibold break-words text-[var(--hg-ink)]">{note.match.term}</p>
              {note.match.review_status === 'needs_review' ? (
                // The side panel shows the mark only: a link would leave the post.
                <p className="mt-1.5 rounded-[4px] bg-amber-50 px-2 py-1 text-xs leading-relaxed font-semibold text-amber-900">
                  {NOT_REVIEWED_TAG}.
                </p>
              ) : null}
              <p className="mt-1 leading-relaxed text-[var(--hg-ink)]">
                {note.match.literal_meaning}
              </p>
              {note.match.usage_note ? (
                <p className="mt-1 leading-relaxed text-[var(--hg-muted)]">
                  {note.match.usage_note}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
        <p className="text-xs leading-relaxed text-[var(--hg-muted)]">{NOTES_DISCLAIMER}</p>
      </section>
    )
  }

  return (
    <section className={cn('space-y-3', className)} aria-label="Cultural context">
      <div>
        <h3 className={HEADING_CLASS}>Cultural context</h3>
        <p className="mt-0.5 text-xs leading-relaxed text-[var(--hg-muted)]">{NOTES_DISCLAIMER}</p>
      </div>
      {isLoading ? (
        <div
          className="flex items-center gap-2.5 rounded-[4px] border border-[var(--hg-border)] p-4 text-sm text-[var(--hg-muted)]"
          role="status"
        >
          <Loader2 className="size-4 shrink-0 animate-spin" aria-hidden />
          Looking up cultural notes…
        </div>
      ) : isError ? (
        <p className="rounded-[4px] border border-dashed border-[var(--hg-border)] p-4 text-sm text-[var(--hg-muted)]">
          The cultural notes could not be loaded. The label and explanation above are not
          affected.
        </p>
      ) : notes.length === 0 ? (
        <p className="rounded-[4px] border border-dashed border-[var(--hg-border)] p-4 text-sm leading-relaxed text-[var(--hg-muted)]">
          No cultural notes for the words in this post yet. You can browse the notes or suggest
          one in{' '}
          <Link to="/cultural-context" className="font-medium text-[var(--hg-brand)] hover:underline">
            Cultural Context
          </Link>
          .
        </p>
      ) : (
        <>
          <ul className="space-y-3">
            {notes.map((note) => (
              <NoteCard key={note.match.term_id} note={note} />
            ))}
          </ul>
          <p className="text-xs">
            <Link to="/cultural-context" className="font-medium text-[var(--hg-brand)] hover:underline">
              See all notes
            </Link>
          </p>
        </>
      )}
    </section>
  )
}
