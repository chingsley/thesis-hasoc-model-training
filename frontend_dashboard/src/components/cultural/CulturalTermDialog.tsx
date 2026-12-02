import { useState, type ReactNode } from 'react'
import { Loader2 } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useCulturalTermMutations } from '@/hooks/use-cultural-context'
import { ApiError } from '@/lib/api/http'
import {
  CATEGORY_LABELS,
  CULTURAL_CATEGORIES,
  HARM_LABELS,
  HARM_POTENTIALS,
  LANGUAGE_NAMES,
  NOT_REVIEWED_TAG,
} from '@/lib/cultural-context'
import type {
  CulturalCategory,
  CulturalReviewStatus,
  CulturalTerm,
  HarmPotential,
  Language,
} from '@/lib/types'

interface CulturalTermDialogProps {
  open: boolean
  onClose: () => void
  language: Language
  /** Platform administrators add and edit notes directly; everyone else sends a suggestion. */
  isAdmin: boolean
  /** The note being edited (administrators only); omitted for a new note or suggestion. */
  term?: CulturalTerm | null
}

const CATEGORY_ITEMS = CULTURAL_CATEGORIES.map((value) => ({
  value,
  label: CATEGORY_LABELS[value],
}))
const HARM_ITEMS = HARM_POTENTIALS.map((value) => ({ value, label: HARM_LABELS[value] }))
const NOTE_STATUS_ITEMS: { value: CulturalReviewStatus; label: string }[] = [
  { value: 'reviewed', label: 'Reviewed (checked by a native speaker or a named source)' },
  { value: 'needs_review', label: 'Not yet reviewed (shown with a mark)' },
]
// Offered only while editing a suggestion, so that its wording can be changed before a decision.
const SUGGESTION_STATUS_ITEM: { value: CulturalReviewStatus; label: string } = {
  value: 'suggested',
  label: 'Suggestion (held, not shown)',
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    try {
      const parsed = JSON.parse(err.message) as { detail?: unknown }
      if (typeof parsed.detail === 'string') return parsed.detail
      if (Array.isArray(parsed.detail)) return 'Please check the fields and try again.'
    } catch {
      /* plain text */
    }
    return err.message || 'The request failed.'
  }
  return 'Something went wrong. Please try again.'
}

function FieldRow({
  id,
  label,
  hint,
  children,
}: {
  id: string
  label: string
  hint?: string
  children: ReactNode
}) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint ? <p className="text-xs leading-relaxed text-[var(--hg-muted)]">{hint}</p> : null}
    </div>
  )
}

function CulturalTermForm({
  onClose,
  language,
  isAdmin,
  term,
}: Omit<CulturalTermDialogProps, 'open'>) {
  const editing = term != null
  const { create, update } = useCulturalTermMutations()
  const [name, setName] = useState(term?.term ?? '')
  const [variants, setVariants] = useState(term?.variants.join(', ') ?? '')
  const [category, setCategory] = useState<CulturalCategory | ''>(term?.category ?? '')
  const [meaning, setMeaning] = useState(term?.literal_meaning ?? '')
  const [usage, setUsage] = useState(term?.usage_note ?? '')
  const [target, setTarget] = useState(term?.target_group ?? '')
  const [harm, setHarm] = useState<HarmPotential | ''>(term?.harm_potential ?? '')
  const [source, setSource] = useState(term?.source ?? '')
  const [status, setStatus] = useState<CulturalReviewStatus>(term?.review_status ?? 'reviewed')
  const [reviewedBy, setReviewedBy] = useState(term?.reviewed_by ?? '')
  const [error, setError] = useState<string | null>(null)

  const busy = create.isPending || update.isPending
  const languageName = LANGUAGE_NAMES[term?.language ?? language]
  const statusItems =
    term?.review_status === 'suggested'
      ? [SUGGESTION_STATUS_ITEM, ...NOTE_STATUS_ITEMS]
      : NOTE_STATUS_ITEMS

  const handleSubmit = async () => {
    const cleanName = name.trim()
    const cleanMeaning = meaning.trim()
    if (cleanName.length < 2) return setError('Enter the term.')
    if (!category) return setError('Choose the kind of term.')
    if (cleanMeaning.length < 2) return setError('Say what the term means.')
    if (!harm) return setError('Choose when the term is harmful.')
    setError(null)

    const fields = {
      term: cleanName,
      variants: variants
        .split(',')
        .map((item) => item.trim())
        .filter((item) => item !== ''),
      category,
      literal_meaning: cleanMeaning,
      usage_note: usage.trim(),
      target_group: target.trim() || null,
      harm_potential: harm,
      source: source.trim(),
      // A suggestion left as it is stays held: the status is then not sent at all. Only a
      // reviewed note says who checked it.
      ...(isAdmin && status !== 'suggested' ? { review_status: status } : {}),
      ...(isAdmin && status === 'reviewed' ? { reviewed_by: reviewedBy.trim() || null } : {}),
    }
    try {
      if (editing) {
        await update.mutateAsync({ id: term.id, changes: fields })
        toast.success('Note saved')
      } else {
        const created = await create.mutateAsync({ language, ...fields })
        if (created.review_status === 'reviewed') {
          toast.success('Note added', { description: 'It is now shown beside matching posts.' })
        } else if (created.review_status === 'needs_review') {
          toast.success('Note added as not yet reviewed', {
            description: `It is shown beside matching posts with the mark “${NOT_REVIEWED_TAG}”.`,
          })
        } else {
          toast.success('Suggestion sent', {
            description: 'It will be shown after an administrator accepts it.',
          })
        }
      }
      onClose()
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {editing ? 'Edit note' : isAdmin ? 'Add a term' : 'Suggest a term'}
        </DialogTitle>
        <DialogDescription>
          {isAdmin
            ? `A note for ${languageName} posts. Write only what you can support with a source or a native speaker's knowledge.`
            : `Suggest a note for ${languageName} posts. An administrator checks every suggestion before it is shown to anyone.`}
        </DialogDescription>
      </DialogHeader>

      <div className="max-h-[60vh] space-y-4 overflow-y-auto pr-1">
        <FieldRow
          id="cultural-term"
          label="Term"
          hint="Write it with tone marks if you can. Posts written without them are still matched."
        >
          <Input
            id="cultural-term"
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
        <FieldRow id="cultural-meaning" label="What it means">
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
        <FieldRow id="cultural-target" label="Who it refers to" hint="Optional.">
          <Input
            id="cultural-target"
            value={target}
            maxLength={120}
            onChange={(e) => setTarget(e.target.value)}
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
        {isAdmin ? (
          <>
            <FieldRow
              id="cultural-status"
              label="Status"
              hint={`Reviewed notes and notes not yet reviewed are both shown to everyone. A note that is not yet reviewed carries the mark “${NOT_REVIEWED_TAG}”.`}
            >
              <Select
                value={status}
                onValueChange={(value) => setStatus(value as CulturalReviewStatus)}
                items={statusItems}
              >
                <SelectTrigger id="cultural-status" className="h-9 w-full data-[size=default]:h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {statusItems.map((item) => (
                    <SelectItem key={item.value} value={item.value}>
                      {item.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </FieldRow>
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
          </>
        ) : null}
        {error ? (
          <p className="text-sm text-destructive" role="alert">
            {error}
          </p>
        ) : null}
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button type="button" onClick={handleSubmit} disabled={busy}>
          {busy ? <Loader2 className="size-4 animate-spin" aria-hidden /> : null}
          {editing || isAdmin ? 'Save note' : 'Send suggestion'}
        </Button>
      </DialogFooter>
    </>
  )
}

/** Form for suggesting a note (everyone) or adding and editing one (platform administrators). */
export function CulturalTermDialog({ open, onClose, ...form }: CulturalTermDialogProps) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="sm:max-w-lg">
        {/* Remount per note so the fields always start from the note being edited. */}
        {open ? <CulturalTermForm key={form.term?.id ?? 'new'} onClose={onClose} {...form} /> : null}
      </DialogContent>
    </Dialog>
  )
}
