import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createCulturalTerm,
  deleteCulturalTerm,
  fetchCulturalTerms,
  matchCulturalTerms,
  updateCulturalTerm,
  type CulturalTermsQuery,
} from '@/lib/api/client'
import type { CulturalTermInput, Language } from '@/lib/types'

/** Lexicon notes for one language. `enabled` lets admin-only lists stay idle for other users. */
export function useCulturalTerms(query: CulturalTermsQuery, enabled = true) {
  return useQuery({
    queryKey: [
      'cultural-context',
      'terms',
      query.language,
      query.status ?? 'shown',
      query.category ?? 'all',
      query.q?.trim() ?? '',
    ],
    queryFn: () => fetchCulturalTerms(query),
    enabled,
    staleTime: 60_000,
  })
}

/** Notes (reviewed or not yet reviewed) for the culturally specific terms found in one text. */
export function useCulturalMatches(text: string, language: Language) {
  const trimmed = text.trim()
  return useQuery({
    queryKey: ['cultural-context', 'match', language, text],
    queryFn: () => matchCulturalTerms(text, language),
    enabled: trimmed !== '',
    staleTime: 60_000,
  })
}

/** Create, edit, review, accept and delete notes; every change refreshes lists and open panels. */
export function useCulturalTermMutations() {
  const queryClient = useQueryClient()
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['cultural-context'] })

  const create = useMutation({
    mutationFn: (input: CulturalTermInput) => createCulturalTerm(input),
    onSuccess: refresh,
  })
  const update = useMutation({
    mutationFn: ({
      id,
      changes,
    }: {
      id: number
      changes: Partial<Omit<CulturalTermInput, 'language'>>
    }) => updateCulturalTerm(id, changes),
    onSuccess: refresh,
  })
  const remove = useMutation({
    mutationFn: (id: number) => deleteCulturalTerm(id),
    onSuccess: refresh,
  })
  return { create, update, remove }
}
