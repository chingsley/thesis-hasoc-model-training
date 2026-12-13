import type {
  CulturalCategory,
  CulturalMatch,
  CulturalTerm,
  HarmPotential,
} from './types'

/**
 * Wording and helpers for the cultural context notes: what a culturally specific word can mean,
 * who it refers to (stated in the meaning) and when it is harmful. A note explains a word; it
 * never judges a post.
 */

export const CULTURAL_CATEGORIES: CulturalCategory[] = [
  'ethnic_slur',
  'religious_slur',
  'personal_insult',
  'group_reference',
  'context_dependent',
  'proverb_or_idiom',
  'political_reference',
]

export const CATEGORY_LABELS: Record<CulturalCategory, string> = {
  ethnic_slur: 'Insult aimed at an ethnic group',
  religious_slur: 'Insult aimed at a religious group',
  personal_insult: 'Insult aimed at a person',
  group_reference: 'Name of a group or place',
  context_dependent: 'Meaning depends on context',
  proverb_or_idiom: 'Proverb or saying',
  political_reference: 'Political reference',
}

export const HARM_POTENTIALS: HarmPotential[] = [
  'usually_hateful',
  'usually_abusive',
  'context_dependent',
  'usually_neutral',
]

export const HARM_LABELS: Record<HarmPotential, string> = {
  usually_hateful: 'Usually offensive to a group',
  usually_abusive: 'Usually used to insult a person',
  context_dependent: 'Harmful only in some uses',
  usually_neutral: 'Can be harmless or offensive, depending on use',
}

/** Shown wherever notes appear, so a note is never read as a verdict on the post. */
export const NOTES_DISCLAIMER =
  'These notes explain what a word can mean. They do not judge the post: the same word can be harmless in one post and harmful in another.'

/** Mark shown with every note that no native speaker has confirmed yet. */
export const NOT_REVIEWED_TAG = 'Not yet reviewed by a native speaker'

export const LANGUAGE_NAMES = { igbo: 'Igbo', yoruba: 'Yoruba' } as const

/** Several occurrences of one note in a post, merged for display. */
export interface NoteInPost {
  /** The note (taken from its first occurrence). */
  match: CulturalMatch
  /** Every place the term appears in the post. */
  occurrences: CulturalMatch[]
  /** Distinct spellings found in the post, in order of appearance. */
  spellings: string[]
}

export function groupMatches(matches: CulturalMatch[]): NoteInPost[] {
  const byTerm = new Map<number, NoteInPost>()
  for (const match of matches) {
    const existing = byTerm.get(match.term_id)
    if (!existing) {
      byTerm.set(match.term_id, { match, occurrences: [match], spellings: [match.matched_text] })
      continue
    }
    existing.occurrences.push(match)
    if (!existing.spellings.includes(match.matched_text)) existing.spellings.push(match.matched_text)
  }
  return [...byTerm.values()]
}

// --- Matching for the mock-data mode only. The live dashboard asks the API, whose matcher
// --- (backend_api_server/app/cultural_context_service.py) is the tested reference. ---

function normalizeWord(raw: string): string {
  return raw.normalize('NFD').replace(/\p{M}/gu, '').normalize('NFC').toLowerCase()
}

function tokenize(text: string): { norm: string; start: number; end: number }[] {
  const points = Array.from(text)
  const tokens: { norm: string; start: number; end: number }[] = []
  let start = -1
  const flush = (end: number) => {
    if (start < 0) return
    const norm = normalizeWord(points.slice(start, end).join(''))
    if (norm) tokens.push({ norm, start, end })
    start = -1
  }
  points.forEach((ch, index) => {
    if (/[\p{L}\p{N}\p{M}]/u.test(ch)) {
      if (start < 0) start = index
    } else {
      flush(index)
    }
  })
  flush(points.length)
  return tokens
}

/** Comparison key of a term: lower-case words without tone marks, joined by single spaces. */
export function matchKey(term: string): string {
  return tokenize(term)
    .map((token) => token.norm)
    .join(' ')
}

export function mockMatchTerms(text: string, terms: CulturalTerm[]): CulturalMatch[] {
  const tokens = tokenize(text)
  const points = Array.from(text)
  const candidates: { index: number; length: number; term: CulturalTerm }[] = []
  for (const term of terms) {
    // Reviewed notes and notes not yet reviewed are matched; a held suggestion never is.
    if (term.review_status === 'suggested') continue
    const sequences = [term.term, ...term.variants]
      .map((spelling) => tokenize(spelling).map((token) => token.norm))
      .filter((seq) => seq.length > 1 || (seq.length === 1 && seq[0].length >= 3))
    for (const seq of sequences) {
      for (let i = 0; i + seq.length <= tokens.length; i += 1) {
        if (seq.every((word, offset) => tokens[i + offset].norm === word)) {
          candidates.push({ index: i, length: seq.length, term })
        }
      }
    }
  }
  candidates.sort((a, b) => b.length - a.length || a.index - b.index)
  const taken = new Set<number>()
  const chosen: typeof candidates = []
  for (const candidate of candidates) {
    const span = Array.from({ length: candidate.length }, (_, k) => candidate.index + k)
    if (span.some((position) => taken.has(position))) continue
    span.forEach((position) => taken.add(position))
    chosen.push(candidate)
  }
  return chosen
    .sort((a, b) => a.index - b.index)
    .map(({ index, length, term }) => {
      const start = tokens[index].start
      const end = tokens[index + length - 1].end
      return {
        term_id: term.id,
        term: term.term,
        variants: term.variants,
        matched_text: points.slice(start, end).join(''),
        start,
        end,
        category: term.category,
        literal_meaning: term.literal_meaning,
        usage_note: term.usage_note,
        target_group: term.target_group,
        harm_potential: term.harm_potential,
        source: term.source,
        review_status: term.review_status === 'reviewed' ? 'reviewed' : 'needs_review',
        reviewed_by: term.review_status === 'reviewed' ? term.reviewed_by : null,
      }
    })
}
