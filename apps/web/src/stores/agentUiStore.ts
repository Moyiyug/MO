import { create } from 'zustand'

export type AgentContextTarget = {
  kind: 'task' | 'artifact' | 'evidence' | 'tool'
  id: string
}

export type AgentMessageHandoff = {
  conversationId: string
  content: string
  idempotencyKey: string
  status: 'submitting' | 'accepted' | 'failed'
}

interface AgentUiState {
  drafts: Record<string, string>
  handoffs: Record<string, AgentMessageHandoff>
  sidebarOpen: boolean
  contextDrawer: AgentContextTarget | null
  setDraft: (key: string, value: string) => void
  clearDraft: (key: string) => void
  beginHandoff: (handoff: AgentMessageHandoff) => void
  acceptHandoff: (conversationId: string) => void
  failHandoff: (conversationId: string) => void
  clearHandoff: (conversationId: string) => void
  setSidebarOpen: (open: boolean) => void
  openContext: (value: AgentContextTarget) => void
  closeContext: () => void
}

export const useAgentUiStore = create<AgentUiState>((set) => ({
  drafts: {},
  handoffs: {},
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
  beginHandoff: (handoff) =>
    set((state) => ({
      handoffs: { ...state.handoffs, [handoff.conversationId]: handoff },
    })),
  acceptHandoff: (conversationId) =>
    set((state) => {
      const handoff = state.handoffs[conversationId]
      if (!handoff) return {}
      return {
        handoffs: {
          ...state.handoffs,
          [conversationId]: { ...handoff, status: 'accepted' },
        },
      }
    }),
  failHandoff: (conversationId) =>
    set((state) => {
      const handoff = state.handoffs[conversationId]
      if (!handoff) return {}
      return {
        handoffs: {
          ...state.handoffs,
          [conversationId]: { ...handoff, status: 'failed' },
        },
      }
    }),
  clearHandoff: (conversationId) =>
    set((state) => {
      if (!state.handoffs[conversationId]) return {}
      const handoffs = { ...state.handoffs }
      delete handoffs[conversationId]
      return { handoffs }
    }),
  setSidebarOpen: (sidebarOpen) => set({ sidebarOpen }),
  openContext: (contextDrawer) => set({ contextDrawer }),
  closeContext: () => set({ contextDrawer: null }),
}))
