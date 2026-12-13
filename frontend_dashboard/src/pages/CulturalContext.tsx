import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Check, Loader2, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { PageHeader } from '@/components/layout/PageHeader';
import { CulturalTermSheet } from '@/components/cultural/CulturalTermSheet';
import { Button } from '@/components/ui/button';
import { Card, CardAction, CardContent, CardHeader } from '@/components/ui/card';
import { SectionTitle } from '@/components/ui/data-source-badge';
import { DataTable, type DataTableColumn } from '@/components/ui/data-table';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useCulturalTermMutations, useCulturalTerms } from '@/hooks/use-cultural-context';
import { USE_MOCK } from '@/lib/api/config';
import {
  CATEGORY_LABELS,
  CULTURAL_CATEGORIES,
  HARM_LABELS,
  LANGUAGE_NAMES,
  NOTES_DISCLAIMER,
} from '@/lib/cultural-context';
import { useAuthStore } from '@/lib/store/auth';
import { useDashboardStore } from '@/lib/store/dashboard';
import {
  SEGMENT_BUTTON_CLASS,
  SEGMENT_GROUP_CLASS,
} from '@/components/dashboard/TriageTable';
import { cn } from '@/lib/utils';
import type { CulturalCategory, CulturalTerm } from '@/lib/types';

type CategoryFilter = 'all' | CulturalCategory;

/** Approved notes are shown to everyone; suggestions from users are held, for administrators only. */
type NotesView = 'approved' | 'suggested';

const CATEGORY_FILTER_ITEMS: { value: CategoryFilter; label: string; }[] = [
  { value: 'all', label: 'All' },
  ...CULTURAL_CATEGORIES.map((value) => ({ value, label: CATEGORY_LABELS[value] })),
];

// Match Review & Report post search / filter control sizing (PostQueryToolbar).
const QUERY_CONTROL_WRAP = 'relative min-w-0 w-full sm:w-56 sm:max-w-sm';
const QUERY_SEARCH_INPUT =
  'h-9 rounded-[4px] border-[var(--hg-border)] bg-[var(--hg-canvas)] pl-9 text-sm shadow-none focus-visible:border-[var(--hg-brand)] focus-visible:bg-white';
const QUERY_SELECT_TRIGGER =
  'h-9 w-full rounded-[4px] border-[var(--hg-border)] bg-white text-sm font-medium text-[var(--hg-muted)] shadow-none data-[size=default]:h-9 hover:bg-[var(--hg-soft)] hover:text-black';

// The notes table shows only what a reader needs to judge a term in a post. The meaning also
// says who the term refers to, if anyone. The other fields (spellings, category, usage, source,
// reviewer) stay in the lexicon and in the edit form.
const TERM_COLUMNS: DataTableColumn<CulturalTerm>[] = [
  {
    id: 'term',
    header: 'Term',
    className: 'w-[11rem] whitespace-normal',
    cell: (term) => (
      <span className="font-medium break-words text-[var(--hg-ink)]">{term.term}</span>
    ),
  },
  {
    id: 'meaning',
    header: 'What it means',
    className: 'min-w-[20rem] whitespace-normal leading-relaxed',
    cell: (term) => term.literal_meaning,
  },
  {
    id: 'harm',
    header: 'When it is harmful',
    className: 'min-w-[11rem] whitespace-normal leading-relaxed',
    cell: (term) => HARM_LABELS[term.harm_potential],
  },
];

// Same look as the row actions of the Review & Report queue.
const ACTION_BUTTON_CLASS =
  'h-7 rounded-[4px] border border-[var(--hg-border)] bg-white px-2 text-xs font-medium text-[var(--hg-muted)] shadow-none hover:border-[var(--hg-muted)] hover:bg-[var(--hg-soft)] hover:text-[var(--hg-ink)]';

export default function CulturalContext() {
  const language = useDashboardStore((s) => s.language);
  const setLanguage = useDashboardStore((s) => s.setLanguage);
  const user = useAuthStore((s) => s.user);
  const isAdmin = !USE_MOCK && (user?.is_platform_admin ?? false);
  const languageName = LANGUAGE_NAMES[language];

  // A link from a note beside a post opens this page on that note: ?language=&q=.
  const [searchParams, setSearchParams] = useSearchParams();
  const linkedSearch = searchParams.get('q') ?? '';

  const [search, setSearch] = useState(linkedSearch);
  const [debouncedSearch, setDebouncedSearch] = useState(linkedSearch);
  const [category, setCategory] = useState<CategoryFilter>('all');
  const [view, setView] = useState<NotesView>('approved');
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<CulturalTerm | null>(null);
  const [deleting, setDeleting] = useState<CulturalTerm | null>(null);

  useEffect(() => {
    const handle = window.setTimeout(() => setDebouncedSearch(search), 300);
    return () => window.clearTimeout(handle);
  }, [search]);

  // Apply the linked language once, then drop the link's parameters so that the header's
  // language switch and the filters work as usual afterwards.
  useEffect(() => {
    if (!['language', 'q'].some((key) => searchParams.has(key))) return;
    const linkedLanguage = searchParams.get('language');
    if ((linkedLanguage === 'igbo' || linkedLanguage === 'yoruba') && linkedLanguage !== language) {
      setLanguage(linkedLanguage);
    }
    setSearchParams({}, { replace: true });
  }, [searchParams, setSearchParams, language, setLanguage]);

  const filters = {
    language,
    q: debouncedSearch,
    category: category === 'all' ? undefined : category,
  };
  // Both lists are loaded so that the filter can show both counts. Only platform administrators
  // can list suggestions.
  const approved = useCulturalTerms(filters);
  const suggested = useCulturalTerms({ ...filters, status: 'suggested' }, isAdmin);
  const showingSuggestions = isAdmin && view === 'suggested';
  const { data: terms, isLoading, isError } = showingSuggestions ? suggested : approved;
  const viewOptions: { value: NotesView; label: string; }[] = [
    { value: 'approved', label: `Approved (${approved.data?.length ?? 0})` },
    { value: 'suggested', label: `Suggested (${suggested.data?.length ?? 0})` },
  ];
  const { update, remove } = useCulturalTermMutations();
  const busy = update.isPending || remove.isPending;
  const list = terms ?? [];
  const hasFilters = debouncedSearch.trim() !== '' || category !== 'all';

  const handleApprove = (term: CulturalTerm) => {
    const wasSuggestion = term.review_status === 'suggested';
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
    );
  };

  const handleDelete = () => {
    if (!deleting) return;
    const term = deleting;
    remove.mutate(term.id, {
      onSuccess: () => {
        toast.success(`“${term.term}” deleted`);
        setDeleting(null);
      },
      onError: () => toast.error('The note could not be deleted'),
    });
  };

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const rowActions = (term: CulturalTerm) => {
    const pendingReview =
      term.review_status === 'needs_review' || term.review_status === 'suggested';
    return (
      <>
        {pendingReview ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            className={ACTION_BUTTON_CLASS}
            onClick={() => handleApprove(term)}
          >
            <Check className="size-3.5" aria-hidden />
            {term.review_status === 'suggested' ? 'Approve' : 'Mark as reviewed'}
          </Button>
        ) : null}
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={busy}
          className={ACTION_BUTTON_CLASS}
          onClick={() => {
            setEditing(term);
            setFormOpen(true);
          }}
        >
          <Pencil className="size-3.5" aria-hidden />
          Edit
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={busy}
          className={cn(ACTION_BUTTON_CLASS, 'text-destructive hover:text-destructive')}
          onClick={() => setDeleting(term)}
        >
          <Trash2 className="size-3.5" aria-hidden />
          Delete
        </Button>
      </>
    );
  };

  return (
    <div className="space-y-8">
      <PageHeader
        description={`What culturally specific words in ${languageName} posts can mean, who they refer to and when they are harmful.`}
      >
        Cultural Context
      </PageHeader>

      <div className="space-y-1.5 rounded-[4px] border border-[var(--hg-border)] bg-[var(--hg-canvas)] p-4 text-sm leading-relaxed text-[var(--hg-ink)]">
        <p>{NOTES_DISCLAIMER}</p>
        <p className="text-[var(--hg-muted)]">
          HateGuard shows a note beside a post&rsquo;s explanation when the post contains the
          term.
        </p>
      </div>

      <Card>
        <CardHeader className="gap-4 border-b border-[var(--hg-border)] pb-4">
          <SectionTitle
            size="md"
            pageTitle={false}
            description={
              showingSuggestions
                ? `${languageName} notes suggested by users. A suggestion is held until you approve it: it is not shown to other users or beside posts.`
                : `${languageName} terms in the lexicon. Change the language in the header to see the other language.`
            }
          >
            {showingSuggestions ? `Suggested ${languageName} Notes` : `${languageName} Notes`}
          </SectionTitle>
          <CardAction className="self-center">
            <Button type="button" onClick={openCreate} className="h-9 gap-1.5 px-4">
              <Plus aria-hidden />
              {isAdmin ? 'Add new term' : 'Suggest a term'}
            </Button>
          </CardAction>
          <div className="col-span-2 flex min-w-0 flex-col gap-3 xl:flex-row xl:flex-wrap xl:items-center xl:justify-between">
            <div className="flex min-w-0 flex-wrap items-center gap-2.5">
              <div className={QUERY_CONTROL_WRAP}>
                <Search
                  className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-[var(--hg-subtle)]"
                  aria-hidden
                />
                <Input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search terms and meanings"
                  aria-label="Search terms and meanings"
                  className={QUERY_SEARCH_INPUT}
                />
              </div>
              <div className={cn(QUERY_CONTROL_WRAP, 'shrink-0')}>
                <Select
                  value={category}
                  onValueChange={(value) => setCategory(value as CategoryFilter)}
                  items={CATEGORY_FILTER_ITEMS}
                >
                  <SelectTrigger aria-label="Kind of term" className={QUERY_SELECT_TRIGGER}>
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
            </div>
            {isAdmin ? (
              <div className="flex shrink-0 flex-wrap items-center gap-3">
                <div
                  className={cn(SEGMENT_GROUP_CLASS, 'h-9')}
                  role="group"
                  aria-label="Note status"
                >
                  {viewOptions.map((option) => {
                    const active = view === option.value;
                    return (
                      <button
                        key={option.value}
                        type="button"
                        aria-pressed={active}
                        onClick={() => setView(option.value)}
                        className={cn(
                          SEGMENT_BUTTON_CLASS,
                          'h-8 tabular-nums whitespace-nowrap',
                          active
                            ? 'bg-white text-[var(--hg-ink)] shadow-sm'
                            : 'text-[var(--hg-muted)] hover:bg-[var(--hg-soft)] hover:text-black',
                        )}
                      >
                        {option.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : null}
          </div>
        </CardHeader>

        <CardContent className="pt-5">
          {isLoading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-7 w-7 animate-spin text-[var(--hg-subtle)]" />
            </div>
          ) : isError ? (
            <p className="py-10 text-center text-sm text-[var(--hg-muted)]">
              The notes could not be loaded. Please try again.
            </p>
          ) : list.length === 0 ? (
            <div className="px-4 py-10 text-center">
              <p className="text-sm font-medium text-[var(--hg-ink)]">
                {hasFilters
                  ? 'No notes match'
                  : showingSuggestions
                    ? `No suggested ${languageName} notes`
                    : `No ${languageName} notes yet`}
              </p>
              <p className="mt-1.5 text-xs text-[var(--hg-muted)]">
                {hasFilters
                  ? 'Try another search or kind of term.'
                  : showingSuggestions
                    ? 'Terms that users suggest appear here until you approve or delete them.'
                    : isAdmin
                      ? 'Use “Add new term” to add one.'
                      : 'Use “Suggest a term” to propose one.'}
              </p>
            </div>
          ) : (
            <>
              <p className="mb-4 text-xs text-[var(--hg-muted)]" aria-live="polite">
                <span className="font-medium tabular-nums text-[var(--hg-ink)]">{list.length}</span>{' '}
                {list.length === 1 ? 'note' : 'notes'}
              </p>
              <DataTable
                columns={TERM_COLUMNS}
                data={list}
                getRowId={(term) => String(term.id)}
                maxHeight="560px"
                caption={`${languageName} cultural context notes`}
                actions={isAdmin ? rowActions : undefined}
              />
            </>
          )}
        </CardContent>
      </Card>

      <CulturalTermSheet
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
  );
}