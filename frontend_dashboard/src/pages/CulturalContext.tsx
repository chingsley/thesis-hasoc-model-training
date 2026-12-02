import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Check, Loader2, Pencil, Plus, Search, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { PageHeader } from '@/components/layout/PageHeader'
import { CulturalTermDialog } from '@/components/cultural/CulturalTermDialog'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { SectionTitle } from '@/components/ui/data-source-badge'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useCulturalTermMutations, useCulturalTerms } from '@/hooks/use-cultural-context'
import { USE_MOCK } from '@/lib/api/config'
import {
  CATEGORY_LABELS,
  CULTURAL_CATEGORIES,
  HARM_LABELS,
  LANGUAGE_NAMES,
  NOTES_DISCLAIMER,
  NOT_REVIEWED_HINT,
  NOT_REVIEWED_TAG,
} from '@/lib/cultural-context'
import { useAuthStore } from '@/lib/store/auth'
import { useDashboardStore } from '@/lib/store/dashboard'
import { useViewMode } from '@/lib/store/view-mode'
import { cn } from '@/lib/utils'
import type { CulturalCategory, CulturalReviewStatus, CulturalTerm } from '@/lib/types'

type CategoryFilter = 'all' | CulturalCategory

const CATEGORY_FILTER_ITEMS: { value: CategoryFilter; label: string }[] = [
  { value: 'all', label: 'All kinds of term' },
  ...CULTURAL_CATEGORIES.map((value) => ({ value, label: CATEGORY_LABELS[value] })),
]

function formatDate(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso.slice(0, 10)
  return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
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

function TermCard({
  term,
  technical,
  isAdmin,
  busy,
  onApprove,
  onEdit,
  onDelete,
}: {
  term: CulturalTerm
  technical: boolean
  isAdmin: boolean
  busy: boolean
  onApprove: (term: CulturalTerm) => void
  onEdit: (term: CulturalTerm) => void
  onDelete: (term: CulturalTerm) => void
}) {
  const unreviewed = term.review_status === 'needs_review'
  const suggestion = term.review_status === 'suggested'
  return (
    <li
      className={cn(
        'flex flex-col gap-3 rounded-[4px] border bg-white p-4',
        unreviewed || suggestion
          ? 'border-dashed border-[var(--hg-caution-border,#d97706)]'
          : 'border-[var(--hg-border)]',
      )}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 className="min-w-0 text-base font-semibold break-words text-[var(--hg-ink)]">
          {term.term}
        </h3>
        <span className="shrink-0 rounded-[4px] border border-[var(--hg-border)] bg-[var(--hg-canvas)] px-2 py-0.5 text-[11px] font-medium text-[var(--hg-muted)]">
          {CATEGORY_LABELS[term.category]}
        </span>
      </div>

      {unreviewed ? (
        <p className="rounded-[4px] bg-amber-50 px-2.5 py-1.5 text-xs leading-relaxed text-amber-900">
          <span className="font-semibold">{NOT_REVIEWED_TAG}.</span> {NOT_REVIEWED_HINT}
        </p>
      ) : null}
      {suggestion ? (
        <p className="rounded-[4px] bg-amber-50 px-2.5 py-1.5 text-xs leading-relaxed text-amber-900">
          <span className="font-semibold">Suggestion.</span> Held until you accept it: it is not
          shown to other users or beside a post.
        </p>
      ) : null}

      <dl className="space-y-2">
        {term.variants.length > 0 ? (
          <Field label="Other spellings">{term.variants.join(', ')}</Field>
        ) : null}
        <Field label="What it means">{term.literal_meaning}</Field>
        {term.usage_note ? <Field label="How it is used">{term.usage_note}</Field> : null}
        {term.target_group ? <Field label="Who it refers to">{term.target_group}</Field> : null}
        <Field label="When it is harmful">{HARM_LABELS[term.harm_potential]}</Field>
        {term.review_status === 'reviewed' && term.reviewed_by ? (
          <Field label="Checked by">{term.reviewed_by}</Field>
        ) : null}
        {/* A reviewer needs the source of a note that is not reviewed yet, in either view. */}
        {technical || (isAdmin && (unreviewed || suggestion)) ? (
          term.source ? <Field label="Source">{term.source}</Field> : null
        ) : null}
        {technical ? (
          <>
            <Field label="Review status">{term.review_status}</Field>
            <Field label="Category">{term.category}</Field>
            <Field label="Harm potential">{term.harm_potential}</Field>
            <Field label="Match key">{term.match_key}</Field>
            <Field label="Updated">{formatDate(term.updated_at)}</Field>
          </>
        ) : null}
        {isAdmin && term.suggested_by != null ? (
          <Field label="Suggested by">{`user #${term.suggested_by}`}</Field>
        ) : null}
      </dl>

      {isAdmin ? (
        <div className="mt-auto flex flex-wrap items-center justify-end gap-2 border-t border-[var(--hg-border)] pt-3">
          {unreviewed || suggestion ? (
            <Button type="button" size="sm" disabled={busy} onClick={() => onApprove(term)}>
              <Check aria-hidden />
              {suggestion ? 'Approve' : 'Mark as reviewed'}
            </Button>
          ) : null}
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => onEdit(term)}>
            <Pencil aria-hidden />
            Edit
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => onDelete(term)}
            className="text-destructive hover:text-destructive"
          >
            <Trash2 aria-hidden />
            Delete
          </Button>
        </div>
      ) : null}
    </li>
  )
}

export default function CulturalContext() {
  const language = useDashboardStore((s) => s.language)
  const setLanguage = useDashboardStore((s) => s.setLanguage)
  const user = useAuthStore((s) => s.user)
  const isAdmin = !USE_MOCK && (user?.is_platform_admin ?? false)
  const technical = useViewMode() === 'technical'
  const languageName = LANGUAGE_NAMES[language]

  // A link from a note beside a post opens this page on that note: ?language=&status=&q=.
  const [searchParams, setSearchParams] = useSearchParams()
  const linkedSearch = searchParams.get('q') ?? ''
  const linkedStatus = searchParams.get('status')

  const [search, setSearch] = useState(linkedSearch)
  const [debouncedSearch, setDebouncedSearch] = useState(linkedSearch)
  const [category, setCategory] = useState<CategoryFilter>('all')
  const [status, setStatus] = useState<CulturalReviewStatus>(
    linkedStatus === 'needs_review' || linkedStatus === 'suggested' ? linkedStatus : 'reviewed',
  )
  const [formOpen, setFormOpen] = useState(false)
  const [editing, setEditing] = useState<CulturalTerm | null>(null)
  const [deleting, setDeleting] = useState<CulturalTerm | null>(null)

  useEffect(() => {
    const handle = window.setTimeout(() => setDebouncedSearch(search), 300)
    return () => window.clearTimeout(handle)
  }, [search])

  // Apply the linked language once, then drop the link's parameters so that the header's
  // language switch and the filters work as usual afterwards.
  useEffect(() => {
    if (!['language', 'status', 'q'].some((key) => searchParams.has(key))) return
    const linkedLanguage = searchParams.get('language')
    if ((linkedLanguage === 'igbo' || linkedLanguage === 'yoruba') && linkedLanguage !== language) {
      setLanguage(linkedLanguage)
    }
    setSearchParams({}, { replace: true })
  }, [searchParams, setSearchParams, language, setLanguage])

  const filters = {
    language,
    q: debouncedSearch,
    category: category === 'all' ? undefined : category,
  }
  // Everyone sees the reviewed notes and the notes not yet reviewed. Suggestions from users are
  // held, and only platform administrators see them.
  const reviewed = useCulturalTerms({ ...filters, status: 'reviewed' })
  const unreviewed = useCulturalTerms({ ...filters, status: 'needs_review' })
  const suggestions = useCulturalTerms({ ...filters, status: 'suggested' }, isAdmin)
  const { update, remove } = useCulturalTermMutations()
  const busy = update.isPending || remove.isPending

  const tab: CulturalReviewStatus = status === 'suggested' && !isAdmin ? 'reviewed' : status
  const active = tab === 'suggested' ? suggestions : tab === 'needs_review' ? unreviewed : reviewed
  const terms = active.data ?? []
  const hasFilters = debouncedSearch.trim() !== '' || category !== 'all'
  const tabs: [CulturalReviewStatus, string][] = [
    ['reviewed', `Reviewed (${reviewed.data?.length ?? 0})`],
    ['needs_review', `Not yet reviewed (${unreviewed.data?.length ?? 0})`],
    ...(isAdmin
      ? ([['suggested', `Suggestions (${suggestions.data?.length ?? 0})`]] as [
          CulturalReviewStatus,
          string,
        ][])
      : []),
  ]

  const handleApprove = (term: CulturalTerm) => {
    const wasSuggestion = term.review_status === 'suggested'
    update.mutate(
      { id: term.id, changes: { review_status: 'reviewed' } },
      {
        onSuccess: () =>
          wasSuggestion
            ? toast.success(`“${term.term}” approved`, {
                description: 'The note is now shown to everyone and beside matching posts.',
              })
            : toast.success(`“${term.term}” marked as reviewed`, {
                description: 'It no longer carries the “not yet reviewed” mark.',
              }),
        onError: () => toast.error('The note could not be updated'),
      },
    )
  }

  const handleDelete = () => {
    if (!deleting) return
    const term = deleting
    remove.mutate(term.id, {
      onSuccess: () => {
        toast.success(`“${term.term}” deleted`)
        setDeleting(null)
      },
      onError: () => toast.error('The note could not be deleted'),
    })
  }

  const openCreate = () => {
    setEditing(null)
    setFormOpen(true)
  }

  return (
    <div className="space-y-8">
      <PageHeader
        description={
          technical
            ? `The lexicon behind the cultural context notes: ${languageName} terms with category, harm potential, source and match key.`
            : `What culturally specific words in ${languageName} posts can mean, who they refer to and when they are harmful.`
        }
        actions={
          <Button type="button" onClick={openCreate} className="h-9 gap-1.5 px-4">
            <Plus aria-hidden />
            {isAdmin ? 'Add a term' : 'Suggest a term'}
          </Button>
        }
      >
        Cultural Context
      </PageHeader>

      <div className="space-y-1.5 rounded-[4px] border border-[var(--hg-border)] bg-[var(--hg-canvas)] p-4 text-sm leading-relaxed text-[var(--hg-ink)]">
        <p>{NOTES_DISCLAIMER}</p>
        <p className="text-[var(--hg-muted)]">
          HateGuard shows a note beside a post&rsquo;s explanation when the post contains the
          term. A note that no native speaker has checked yet is shown too, with the mark
          &ldquo;{NOT_REVIEWED_TAG}&rdquo;.
        </p>
      </div>

      <Card>
        <CardHeader className="gap-4 border-b border-[var(--hg-border)] pb-4">
          <SectionTitle
            size="md"
            pageTitle={false}
            description={
              tab === 'suggested'
                ? 'Notes suggested by users. A suggestion is held until you accept it: it is not shown to other users or beside posts.'
                : tab === 'needs_review'
                  ? `${languageName} notes that no native speaker has checked yet. They are shown beside posts with the mark “${NOT_REVIEWED_TAG}”.${
                      isAdmin ? ' Mark a note as reviewed only after a native speaker has checked it.' : ''
                    }`
                  : `${languageName} notes that a native speaker has checked or that come from a named source. Change the language in the header to see the other language.`
            }
          >
            {tab === 'suggested'
              ? `Suggested ${languageName} Notes`
              : tab === 'needs_review'
                ? `${languageName} Notes Not Yet Reviewed`
                : `Reviewed ${languageName} Notes`}
          </SectionTitle>
          <div className="flex flex-col gap-3 md:flex-row md:items-center">
            <div className="relative min-w-0 flex-1">
              <Search
                className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-[var(--hg-subtle)]"
                aria-hidden
              />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search terms and meanings"
                aria-label="Search terms and meanings"
                className="h-9 pl-8"
              />
            </div>
            {/* The wrapper sets the width: the trigger's own width classes would not win here. */}
            <div className="w-full shrink-0 md:w-72">
              <Select
                value={category}
                onValueChange={(value) => setCategory(value as CategoryFilter)}
                items={CATEGORY_FILTER_ITEMS}
              >
                <SelectTrigger
                  aria-label="Kind of term"
                  className="h-9 w-full data-[size=default]:h-9"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CATEGORY_FILTER_ITEMS.map((item) => (
                    <SelectItem key={item.value} value={item.value}>
                      {item.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div
              className="flex w-fit shrink-0 rounded-[4px] border border-[var(--hg-border)] bg-[var(--hg-canvas)] p-0.5"
              role="group"
              aria-label="Review status"
            >
              {tabs.map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={tab === value}
                  onClick={() => setStatus(value)}
                  className={cn(
                    'cursor-pointer rounded-[4px] px-2.5 py-1.5 text-xs font-medium whitespace-nowrap transition-colors',
                    tab === value
                      ? 'bg-white text-[var(--hg-ink)] shadow-sm'
                      : 'text-[var(--hg-muted)] hover:bg-[var(--hg-soft)] hover:text-black',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        </CardHeader>

        <CardContent className="pt-5">
          {active.isLoading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-7 w-7 animate-spin text-[var(--hg-subtle)]" />
            </div>
          ) : active.isError ? (
            <p className="py-10 text-center text-sm text-[var(--hg-muted)]">
              The notes could not be loaded. Please try again.
            </p>
          ) : terms.length === 0 ? (
            <div className="px-4 py-10 text-center">
              <p className="text-sm font-medium text-[var(--hg-ink)]">
                {hasFilters
                  ? 'No notes match'
                  : tab === 'suggested'
                    ? 'No suggestions are waiting'
                    : tab === 'needs_review'
                      ? `Every ${languageName} note has been reviewed`
                      : `No reviewed ${languageName} notes yet`}
              </p>
              <p className="mt-1.5 text-xs text-[var(--hg-muted)]">
                {hasFilters
                  ? 'Try another search or kind of term, or look under the other tab.'
                  : tab === 'suggested'
                    ? 'Suggestions from users appear here.'
                    : tab === 'needs_review'
                      ? 'Notes that a native speaker still has to check appear here.'
                      : isAdmin
                        ? 'Use “Add a term” to add one, or mark a note under “Not yet reviewed” as reviewed.'
                        : 'Use “Suggest a term” to propose one.'}
              </p>
            </div>
          ) : (
            <>
              <p className="mb-4 text-xs text-[var(--hg-muted)]" aria-live="polite">
                <span className="font-medium tabular-nums text-[var(--hg-ink)]">{terms.length}</span>{' '}
                {terms.length === 1 ? 'note' : 'notes'}
              </p>
              <ul className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {terms.map((term) => (
                  <TermCard
                    key={term.id}
                    term={term}
                    technical={technical}
                    isAdmin={isAdmin}
                    busy={busy}
                    onApprove={handleApprove}
                    onEdit={(target) => {
                      setEditing(target)
                      setFormOpen(true)
                    }}
                    onDelete={setDeleting}
                  />
                ))}
              </ul>
            </>
          )}
        </CardContent>
      </Card>

      <CulturalTermDialog
        open={formOpen}
        onClose={() => setFormOpen(false)}
        language={language}
        isAdmin={isAdmin}
        term={editing}
      />

      <Dialog open={deleting !== null} onOpenChange={(next) => !next && setDeleting(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete this note?</DialogTitle>
            <DialogDescription>
              {deleting
                ? deleting.review_status === 'suggested'
                  ? `The suggestion “${deleting.term}” will be removed. This cannot be undone.`
                  : `“${deleting.term}” will no longer be shown beside posts. This cannot be undone.`
                : ''}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setDeleting(null)} disabled={busy}>
              Cancel
            </Button>
            <Button type="button" variant="destructive" onClick={handleDelete} disabled={busy}>
              {remove.isPending ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
              Delete note
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
