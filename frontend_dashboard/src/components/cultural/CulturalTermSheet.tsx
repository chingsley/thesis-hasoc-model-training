import { useRef, useState, type ReactNode, type RefObject } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  SIDE_SHEET_CANCEL_CLASS,
  SIDE_SHEET_SUBMIT_CLASS,
  SideSheet,
  SideSheetBody,
  SideSheetFooter,
  SideSheetHeader,
  SideSheetSection,
} from '@/components/ui/side-sheet';
import { Textarea } from '@/components/ui/textarea';
import { useCulturalTermMutations } from '@/hooks/use-cultural-context';
import { ApiError } from '@/lib/api/http';
import {
  CATEGORY_LABELS,
  CULTURAL_CATEGORIES,
  HARM_LABELS,
  HARM_POTENTIALS,
  LANGUAGE_NAMES,
} from '@/lib/cultural-context';
import type {
  CulturalCategory,
  CulturalReviewStatus,
  CulturalTerm,
  HarmPotential,
  Language,
} from '@/lib/types';

interface CulturalTermSheetProps {
  open: boolean;
  onClose: () => void;
  language: Language;
  /** Platform administrators add and edit notes directly; everyone else sends a suggestion. */
  isAdmin: boolean;
  /** The note being edited (administrators only); omitted for a new note or suggestion. */
  term?: CulturalTerm | null;
}

const CATEGORY_ITEMS = CULTURAL_CATEGORIES.map((value) => ({
  value,
  label: CATEGORY_LABELS[value],
}));
const HARM_ITEMS = HARM_POTENTIALS.map((value) => ({ value, label: HARM_LABELS[value] }));
// A note is either approved (shown to everyone) or a user's suggestion that is held until an
// administrator approves it. The status is chosen only while editing a suggestion; every note an
// administrator adds or edits is approved.
const SUGGESTION_STATUS_ITEMS: { value: CulturalReviewStatus; label: string; }[] = [
  { value: 'suggested', label: 'Suggested (held, not shown)' },
  { value: 'reviewed', label: 'Approved (shown to everyone)' },
];

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    try {
      const parsed = JSON.parse(err.message) as { detail?: unknown; };
      if (typeof parsed.detail === 'string') return parsed.detail;
      if (Array.isArray(parsed.detail)) return 'Please check the fields and try again.';
    } catch {
      /* plain text */
    }
    return err.message || 'The request failed.';
  }
  return 'Something went wrong. Please try again.';
}

function FieldRow({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint ? <p className="text-xs leading-relaxed text-[var(--hg-muted)]">{hint}</p> : null}
    </div>
  );
}

function CulturalTermForm({
  onClose,
  language,
  isAdmin,
  term,
  termInputRef,
  mutations: { create, update },
}: Omit<CulturalTermSheetProps, 'open'> & {
  termInputRef: RefObject<HTMLInputElement | null>;
  mutations: ReturnType<typeof useCulturalTermMutations>;
}) {
  const editing = term != null;
  const [name, setName] = useState(term?.term ?? '');
  const [variants, setVariants] = useState(term?.variants.join(', ') ?? '');
  const [category, setCategory] = useState<CulturalCategory | ''>(term?.category ?? '');
  const [meaning, setMeaning] = useState(term?.literal_meaning ?? '');
  const [usage, setUsage] = useState(term?.usage_note ?? '');
  const [harm, setHarm] = useState<HarmPotential | ''>(term?.harm_potential ?? '');
  const [source, setSource] = useState(term?.source ?? '');
  const editingSuggestion = term?.review_status === 'suggested';
  const [status, setStatus] = useState<CulturalReviewStatus>(
    editingSuggestion ? 'suggested' : 'reviewed',
  );
  const [reviewedBy, setReviewedBy] = useState(term?.reviewed_by ?? '');
  const [error, setError] = useState<string | null>(null);

  const busy = create.isPending || update.isPending;
  const languageName = LANGUAGE_NAMES[term?.language ?? language];

  const handleSubmit = async () => {
    const cleanName = name.trim();
    const cleanMeaning = meaning.trim();
    if (cleanName.length < 2) return setError('Enter the term.');
    if (!category) return setError('Choose the kind of term.');
    if (cleanMeaning.length < 2) return setError('Say what the term means.');
    if (!harm) return setError('Choose when the term is harmful.');
    setError(null);

    const fields = {
      term: cleanName,
      variants: variants
        .split(',')
        .map((item) => item.trim())
        .filter((item) => item !== ''),
      category,
      literal_meaning: cleanMeaning,
      usage_note: usage.trim(),
      // Who a term refers to is stated in the meaning; target_group is no longer edited here,
      // so an edit leaves the stored value as it is.
      harm_potential: harm,
      source: source.trim(),
      // A suggestion left as it is stays held: the status is then not sent at all. Only a
      // reviewed note says who checked it.
      ...(isAdmin && status !== 'suggested' ? { review_status: status } : {}),
      ...(isAdmin && status === 'reviewed' ? { reviewed_by: reviewedBy.trim() || null } : {}),
    };
    try {
      if (editing) {
        await update.mutateAsync({ id: term.id, changes: fields });
        toast.success('Note saved');
      } else {
        const created = await create.mutateAsync({ language, ...fields });
        if (created.review_status !== 'suggested') {
          toast.success('Note added', { description: 'It is now shown beside matching posts.' });
        } else {
          toast.success('Suggestion sent', {
            description: 'It will be shown after an administrator accepts it.',
          });
        }
      }
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <>
      <SideSheetHeader
        title={editing ? 'Edit note' : isAdmin ? 'Add new term' : 'Suggest a term'}
        description={
          isAdmin
            ? `A note for ${languageName} posts. Write only what you can support with a source or a native speaker's knowledge.`
            : `Suggest a note for ${languageName} posts. An administrator checks every suggestion before it is shown to anyone.`
        }
        closeDisabled={busy}
      />

      <SideSheetBody>
        <SideSheetSection heading="The term" className="space-y-4">
          <FieldRow
            id="cultural-term"
            label="Term"
            hint="Write it with tone marks if you can. Posts written without them are still matched."
          >
            <Input
              id="cultural-term"
              ref={termInputRef}
              value={name}
              maxLength={80}
              onChange={(e) => setName(e.target.value)}
            />
          </FieldRow>
          <FieldRow
            id="cultural-variants"
            label="Other spellings"
            hint="Optional. Separate them with commas."
          >
            <Input
              id="cultural-variants"
              value={variants}
              onChange={(e) => setVariants(e.target.value)}
            />
          </FieldRow>
          <FieldRow id="cultural-category" label="Kind of term">
            <Select
              value={category === '' ? null : category}
              onValueChange={(value) => setCategory(value as CulturalCategory)}
              items={CATEGORY_ITEMS}
            >
              <SelectTrigger id="cultural-category" className="h-9 w-full data-[size=default]:h-9">
                <SelectValue placeholder="Choose one" />
              </SelectTrigger>
              <SelectContent>
                {CATEGORY_ITEMS.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    {item.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FieldRow>
        </SideSheetSection>

        <SideSheetSection heading="The note" className="space-y-4">
          <FieldRow
            id="cultural-meaning"
            label="What it means"
            hint="If the term refers to a group of people, say which in a second sentence, for example “Used to refer to a person or people from that ethnic group.”"
          >
            <Textarea
              id="cultural-meaning"
              value={meaning}
              maxLength={300}
              onChange={(e) => setMeaning(e.target.value)}
            />
          </FieldRow>
          <FieldRow
            id="cultural-usage"
            label="How it is used"
            hint="Optional. When is it harmful, and when is it not?"
          >
            <Textarea
              id="cultural-usage"
              value={usage}
              maxLength={1000}
              onChange={(e) => setUsage(e.target.value)}
            />
          </FieldRow>
          <FieldRow id="cultural-harm" label="When it is harmful">
            <Select
              value={harm === '' ? null : harm}
              onValueChange={(value) => setHarm(value as HarmPotential)}
              items={HARM_ITEMS}
            >
              <SelectTrigger id="cultural-harm" className="h-9 w-full data-[size=default]:h-9">
                <SelectValue placeholder="Choose one" />
              </SelectTrigger>
              <SelectContent>
                {HARM_ITEMS.map((item) => (
                  <SelectItem key={item.value} value={item.value}>
                    {item.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </FieldRow>
        </SideSheetSection>

        <SideSheetSection heading="Source" className="space-y-4">
          <FieldRow
            id="cultural-source"
            label="How do you know?"
            hint="For example: I am a native speaker; a dictionary; a published study."
          >
            <Input
              id="cultural-source"
              value={source}
              maxLength={500}
              onChange={(e) => setSource(e.target.value)}
            />
          </FieldRow>
        </SideSheetSection>

        {isAdmin ? (
          <SideSheetSection heading="Review" className="space-y-4">
            {editingSuggestion ? (
              <FieldRow
                id="cultural-status"
                label="Status"
                hint="A suggested note is held: it is not shown to other users or beside posts until it is approved."
              >
                <Select
                  value={status}
                  onValueChange={(value) => setStatus(value as CulturalReviewStatus)}
                  items={SUGGESTION_STATUS_ITEMS}
                >
                  <SelectTrigger id="cultural-status" className="h-9 w-full data-[size=default]:h-9">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {SUGGESTION_STATUS_ITEMS.map((item) => (
                      <SelectItem key={item.value} value={item.value}>
                        {item.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </FieldRow>
            ) : null}
            {status === 'reviewed' ? (
              <FieldRow
                id="cultural-reviewed-by"
                label="Checked by"
                hint="Shown beside the note, for example “Native Yoruba speaker”. Do not enter an email address."
              >
                <Input
                  id="cultural-reviewed-by"
                  value={reviewedBy}
                  maxLength={120}
                  onChange={(e) => setReviewedBy(e.target.value)}
                />
              </FieldRow>
            ) : null}
          </SideSheetSection>
        ) : null}
      </SideSheetBody>

      {error ? (
        <p className="border-t border-[var(--hg-border)] px-6 py-3 text-sm text-destructive" role="alert">
          {error}
        </p>
      ) : null}

      <SideSheetFooter>
        <Button
          type="button"
          variant="outline"
          onClick={onClose}
          disabled={busy}
          className={SIDE_SHEET_CANCEL_CLASS}
        >
          Cancel
        </Button>
        <Button
          type="button"
          onClick={handleSubmit}
          disabled={busy}
          className={SIDE_SHEET_SUBMIT_CLASS}
        >
          {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
          {editing || isAdmin ? 'Save note' : 'Send suggestion'}
        </Button>
      </SideSheetFooter>
    </>
  );
}

/**
 * Right-side sheet for suggesting a note (everyone) or adding and editing one (platform
 * administrators), in the same layout as the relabel sheet.
 */
export function CulturalTermSheet({ open, onClose, ...form }: CulturalTermSheetProps) {
  const termInputRef = useRef<HTMLInputElement>(null);
  // Held here so that the sheet cannot be closed while a save is in progress.
  const mutations = useCulturalTermMutations();
  const busy = mutations.create.isPending || mutations.update.isPending;
  return (
    <SideSheet open={open} onClose={onClose} busy={busy} initialFocus={termInputRef}>
      {/* Remount per note so the fields always start from the note being edited. */}
      <CulturalTermForm
        key={form.term?.id ?? 'new'}
        onClose={onClose}
        termInputRef={termInputRef}
        mutations={mutations}
        {...form}
      />
    </SideSheet>
  );
}
