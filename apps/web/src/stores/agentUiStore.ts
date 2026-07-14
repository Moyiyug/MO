import { create } from 'zustand'

export type AgentContextTarget = {
  kind: 'task' | 'artifact' | 'evidence' | 'tool'
  id: string
}

interface AgentUiState {
  drafts: Record<string, string>
  sidebarOpen: boolean
  contextDrawer: AgentContextTarget | null
  setDraft: (key: string, value: string) => void
  clearDraft: (key: string) => void
  setSidebarOpen: (open: boolean) => void
  openContext: (value: AgentContextTarget) => void
  closeContext: () => void
}

export const useAgentUiStore = create<AgentUiState>((set) => ({
  drafts: {},
  sidebarOpen: false,
  contextDrawer: null,
  setDraft: (key, value) =>
    set((state) => ({ drafts: { ...state.drafts, [key]: value } })),
  clearDraft: (key) =>
    set((state) => {
      const drafts = { ...state.drafts }
      delete drafts[key]
      return { drafts }
    }),
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
  openContext: (contextDrawer) => set({ contextDrawer }),
  closeContext: () => set({ contextDrawer: null }),
}))
