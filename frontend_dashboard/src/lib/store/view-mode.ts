import { create } from 'zustand'
import { persist } from 'zustand/middleware'

/**
 * Dashboard-wide choice between the plain-language (non-expert) and technical (expert) designs.
 * Pages that offer both views read this setting (see routeSupportsViewMode). Switching on one such
 * page applies on the others too, and the browser remembers the choice.
 */
export type ViewMode = 'plain' | 'technical'

/** View shown on a browser's first visit. */
export const DEFAULT_VIEW_MODE: ViewMode = 'plain'

export const VIEW_MODES: { value: ViewMode; label: string; title: string }[] = [
  { value: 'plain', label: 'Plain language', title: 'Simple view for everyday users' },
  { value: 'technical', label: 'Technical', title: 'Detailed view for analysts' },
]

/** Routes whose UI changes between plain and technical (toggle shown on these only). */
const VIEW_MODE_PATHS = new Set([
  '/',
  '/analysis',
  '/explainability',
  '/performance',
  '/testing',
])

export function routeSupportsViewMode(pathname: string): boolean {
  const path = pathname.replace(/\/$/, '') || '/'
  return VIEW_MODE_PATHS.has(path)
}

interface ViewModeState {
  viewMode: ViewMode
  setViewMode: (viewMode: ViewMode) => void
}

export const useViewModeStore = create<ViewModeState>()(
  persist(
    (set) => ({
      viewMode: DEFAULT_VIEW_MODE,
      setViewMode: (viewMode) => set({ viewMode }),
    }),
    { name: 'hateguard-view-mode' },
  ),
)

export function useViewMode(): ViewMode {
  return useViewModeStore((s) => s.viewMode)
}
