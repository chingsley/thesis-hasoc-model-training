import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { Loader2 } from 'lucide-react'
import { useCulturalMatches } from '@/hooks/use-cultural-context'
import {
  CATEGORY_LABELS,
  HARM_LABELS,
  NOTES_DISCLAIMER,
  NOT_REVIEWED_HINT,
  NOT_REVIEWED_TAG,
  groupMatches,
  matchKey,
  matchWordKeys,
  methodsRelyingOn,
  type NoteInPost,
} from '@/lib/cultural-context'
import { consensusKeyWords } from '@/lib/explain-consensus'
import { cn } from '@/lib/utils'
import type { CulturalMatch, ExplanationPayload, Language } from '@/lib/types'

interface CulturalContextPanelProps {
  /** The post exactly as shown; the notes are matched against this text. */
  text: string
  language: Language
  /**
   * plain: beside the plain-language explanation · technical: beside the method panels ·
   * compact: short list for the Review & Report side panel (renders nothing without a note).
   */
  variant: 'plain' | 'technical' | 'compact'
  /** Explanation results so far, used to mark the words the model also relied on. */
  explanation?: ExplanationPayload | null
  /** True while any explanation method is still running; reliance marks wait for all of them. */
  explanationLoading?: boolean
  className?: string
}

function Field({ label, children }: { label: string; children: string }) {
  return (
    <div className="grid grid-cols-1 gap-x-3 gap-y-0.5 sm:grid-cols-[8.5rem_1fr]">
      <dt className="text-xs font-medium text-[var(--hg-muted)]">{label}</dt>
      <dd className="min-w-0 text-sm leading-relaxed break-words text-[var(--hg-ink)]">
        {children}
      </dd>
    </div>
  )
}

/** Where the note's own entry is on the Cultural Context page (its language, tab and term). */
function noteHref(match: CulturalMatch, language: Language): string {
  const params = new URLSearchParams({
    language,
    status: match.review_status,
    q: match.term,
  })
  return `/cultural-context?${params.toString()}`
}

/** Mark for a note that no native speaker has confirmed yet; the full form links to the note. */
function NotReviewedMark({
  match,
  language,
  compact = false,
}: {
  match: CulturalMatch
  language: Language
  compact?: boolean
}) {
  return (
    <p
      className={cn(
        'rounded-[4px] bg-amber-50 text-xs leading-relaxed text-amber-900',
        compact ? 'mt-1.5 px-2 py-1' : 'px-2.5 py-1.5',
      )}
    >
      <span className="font-semibold">{NOT_REVIEWED_TAG}.</span>
      {/* The side panel of Review & Report shows the mark only: a link would leave the post. */}
      {compact ? null : (
        <>
          {' '}
          {NOT_REVIEWED_HINT}{' '}
          <Link
            to={noteHref(match, language)}
            className="font-medium underline underline-offset-2 hover:no-underline"
          >
            Open this note
          </Link>
        </>
      )}
    </p>
  )
}

function writtenAs(note: NoteInPost): string | null {
  // A difference of capital letters only is not worth pointing out.
  const canonical = note.match.term.normalize('NFC').toLowerCase()
  const different = note.spellings.filter(
    (spelling) => spelling.normalize('NFC').toLowerCase() !== canonical,
  )
  if (different.length === 0) return null
  return different.map((spelling) => `“${spelling}”`).join(', ')
}

function NoteCard({
  note,
  language,
  variant,
  reliedPlain,
  reliedMethods,
}: {
  note: NoteInPost
  language: Language
  variant: 'plain' | 'technical'
  /** Plain view: the term is one of the key words highlighted in the explanation. */
  reliedPlain: boolean
  /** Technical view: methods ranking the term among their strongest tokens; null while loading. */
  reliedMethods: string[] | null
}) {
  const { match } = note
  const written = writtenAs(note)
  const unreviewed = match.review_status === 'needs_review'
  return (
    <li
      className={cn(
        'space-y-3 rounded-[4px] border bg-white p-3.5',
        unreviewed
          ? 'border-dashed border-[var(--hg-caution-border,#d97706)]'
          : 'border-[var(--hg-border)]',
      )}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <p className="min-w-0 text-[15px] font-semibold break-words text-[var(--hg-ink)]">
          {match.term}
          {written ? (
            <span className="ml-2 text-xs font-normal text-[var(--hg-muted)]">
              written here as {written}
            </span>
          ) : null}
        </p>
        <span className="shrink-0 rounded-[4px] border border-[var(--hg-border)] bg-[var(--hg-canvas)] px-2 py-0.5 text-[11px] font-medium text-[var(--hg-muted)]">
          {CATEGORY_LABELS[match.category]}
        </span>
      </div>

      {unreviewed ? <NotReviewedMark match={match} language={language} /> : null}

      <dl className="space-y-2">
        <Field label="What it means">{match.literal_meaning}</Field>
        {match.usage_note ? <Field label="How it is used">{match.usage_note}</Field> : null}
        {match.target_group ? <Field label="Who it refers to">{match.target_group}</Field> : null}
        <Field label="When it is harmful">{HARM_LABELS[match.harm_potential]}</Field>
        {variant === 'technical' ? (
          <>
            <Field label="Category">{match.category}</Field>
            <Field label="Harm potential">{match.harm_potential}</Field>
            <Field label="Match">
              {`${note.occurrences
                .map((occurrence) => `characters ${occurrence.start}–${occurrence.end}`)
                .join('; ')} · key “${matchKey(match.term)}”`}
            </Field>
            <Field label="Review status">{match.review_status}</Field>
            {match.source ? <Field label="Source">{match.source}</Field> : null}
          </>
        ) : null}
        {!unreviewed && match.reviewed_by ? (
          <Field label="Checked by">{match.reviewed_by}</Field>
        ) : null}
      </dl>

      {variant === 'plain' && reliedPlain ? (
        <p className="rounded-[4px] bg-[var(--hg-soft)] px-2.5 py-1.5 text-xs font-medium text-[var(--hg-ink)]">
          HateGuard&rsquo;s explanation also points to this term: it is among the highlighted
          words above.
        </p>
      ) : null}
      {variant === 'technical' && reliedMethods !== null ? (
        <p className="rounded-[4px] bg-[var(--hg-soft)] px-2.5 py-1.5 text-xs font-medium text-[var(--hg-ink)]">
          {reliedMethods.length > 0
            ? `Among the top-ranked tokens of: ${reliedMethods.join(', ')}.`
            : 'Not among the top-ranked tokens of any explanation method.'}
        </p>
      ) : null}
    </li>
  )
}

/**
 * Cultural context for one post: the notes for the culturally specific words found in it, and
 * whether the model's explanation points at the same words. This is the pairing of word-level
 * attributions with cultural notes; the notes explain words and never judge the post. Every
 * note in the lexicon is shown; one that no native speaker has confirmed yet carries the mark
 * "Not yet reviewed by a native speaker". Suggestions from users are held and never appear here.
 */
export function CulturalContextPanel({
  text,
  language,
  variant,
  explanation,
  explanationLoading = false,
  className,
}: CulturalContextPanelProps) {
  const { data: matches, isLoading, isError } = useCulturalMatches(text, language)
  const notes = useMemo(() => groupMatches(matches ?? []), [matches])

  // Plain view: the key words shown above (the four methods merged). Wait until every method
  // has answered, as the plain explanation itself does.
  const keyWordKeys = useMemo(() => {
    if (variant !== 'plain' || !explanation || explanationLoading) return null
    return new Set(consensusKeyWords(text, explanation.methods).keyWords.map((word) => word.key))
  }, [variant, explanation, explanationLoading, text])

  if (variant === 'compact') {
    if (notes.length === 0) return null
    return (
      <section className={cn('space-y-3', className)}>
        <h3 className="text-[11px] font-semibold tracking-wide text-[var(--hg-muted)] uppercase">
          Cultural context
        </h3>
        <ul className="space-y-2">
          {notes.map((note) => (
            <li
              key={note.match.term_id}
              className="rounded-[4px] border border-[var(--hg-border)] bg-white p-3 text-sm"
            >
              <p className="font-semibold break-words text-[var(--hg-ink)]">{note.match.term}</p>
              {note.match.review_status === 'needs_review' ? (
                <NotReviewedMark match={note.match} language={language} compact />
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

  const heading =
    variant === 'plain' ? (
      <h3 className="text-sm font-semibold text-[var(--hg-ink)]">Cultural context</h3>
    ) : (
      <h3 className="text-[11px] font-semibold tracking-wide text-[var(--hg-muted)] uppercase">
        Cultural context
      </h3>
    )

  return (
    <section className={cn('space-y-3', className)} aria-label="Cultural context">
      <div>
        {heading}
        <p className="mt-0.5 text-xs text-[var(--hg-muted)]">
          {variant === 'plain'
            ? 'What the culturally specific words in this post can mean.'
            : 'Lexicon notes matched in this post (tone marks and case ignored; whole words only). Each note shows its review status.'}
        </p>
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
        <div className="space-y-3 rounded-[4px] border border-[var(--hg-border)] bg-[var(--hg-canvas)]/60 p-3.5">
          <ul className="space-y-3">
            {notes.map((note) => (
              <NoteCard
                key={note.match.term_id}
                note={note}
                language={language}
                variant={variant}
                reliedPlain={
                  keyWordKeys !== null &&
                  note.occurrences.some((occurrence) =>
                    matchWordKeys(text, occurrence).some((key) => keyWordKeys.has(key)),
                  )
                }
                reliedMethods={
                  variant === 'technical' && explanation && !explanationLoading
                    ? [
                        ...new Set(
                          note.occurrences.flatMap((occurrence) =>
                            methodsRelyingOn(text, explanation.methods, occurrence),
                          ),
                        ),
                      ]
                    : null
                }
              />
            ))}
          </ul>
          <p className="text-xs leading-relaxed text-[var(--hg-muted)]">
            {NOTES_DISCLAIMER}{' '}
            <Link to="/cultural-context" className="font-medium text-[var(--hg-brand)] hover:underline">
              See all notes
            </Link>
          </p>
        </div>
      )}
    </section>
  )
}
