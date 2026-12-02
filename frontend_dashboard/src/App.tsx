import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { TooltipProvider } from '@/components/ui/tooltip'
import { DashboardLayout } from '@/components/layout/DashboardLayout'
import { RequireAuth } from '@/components/auth/RequireAuth'
import { lazy, Suspense } from 'react'
import { Loader2 } from 'lucide-react'

const Login = lazy(() => import('@/pages/Login'))
const ChangePassword = lazy(() => import('@/pages/ChangePassword'))
const Overview = lazy(() => import('@/pages/Overview'))
const Triage = lazy(() => import('@/pages/Triage'))
const Explainability = lazy(() => import('@/pages/Explainability'))
const CulturalContext = lazy(() => import('@/pages/CulturalContext'))
const Analysis = lazy(() => import('@/pages/Analysis'))
const Testing = lazy(() => import('@/pages/Testing'))
const Performance = lazy(() => import('@/pages/Performance'))
const Settings = lazy(() => import('@/pages/Settings'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30000,
      retry: 1,
    },
  },
})

function PageLoader() {
  return (
    <div className="flex items-center justify-center py-24">
      <Loader2 className="h-7 w-7 animate-spin text-[var(--hg-subtle)]" />
    </div>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<Suspense fallback={<PageLoader />}><Login /></Suspense>} />
            <Route
              path="/change-password"
              element={
                <Suspense fallback={<PageLoader />}>
                  <ChangePassword />
                </Suspense>
              }
            />
            <Route element={<RequireAuth />}>
              <Route element={<DashboardLayout />}>
                <Route index element={<Suspense fallback={<PageLoader />}><Overview /></Suspense>} />
                <Route path="triage" element={<Suspense fallback={<PageLoader />}><Triage /></Suspense>} />
                <Route path="explainability" element={<Suspense fallback={<PageLoader />}><Explainability /></Suspense>} />
                <Route path="cultural-context" element={<Suspense fallback={<PageLoader />}><CulturalContext /></Suspense>} />
                <Route path="analysis" element={<Suspense fallback={<PageLoader />}><Analysis /></Suspense>} />
                <Route path="testing" element={<Suspense fallback={<PageLoader />}><Testing /></Suspense>} />
                <Route path="performance" element={<Suspense fallback={<PageLoader />}><Performance /></Suspense>} />
                <Route path="settings" element={<Suspense fallback={<PageLoader />}><Settings /></Suspense>} />
              </Route>
            </Route>
          </Routes>
        </BrowserRouter>
      </TooltipProvider>
    </QueryClientProvider>
  )
}
