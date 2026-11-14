import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from 'react-router-dom'

import { router } from '@/app/router'
import { Toaster } from '@/components/ui/sonner'
import { KernelApprovalDialog } from '@/features/kernel/KernelApprovalDialog'
import './index.css'
import './styles/reading.css'
import './styles/ds.css'
import './styles/app.css'
import './styles/proposal.css'
import './styles/callpath.css'
import './styles/repro.css'
import './assets/fonts/noto-sans-sc/noto-sans-sc.css'
import './styles/m3.css'
import './styles/memory.css'
import './styles/studio-pages.css'
import './styles/workspace-polish.css'
import './styles/research-refinement.css'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5_000,
      retry: 1,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
      <KernelApprovalDialog />
      <Toaster richColors position="top-right" />
    </QueryClientProvider>
  </StrictMode>,
)
