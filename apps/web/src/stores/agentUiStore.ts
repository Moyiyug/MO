import { create } from 'zustand'

import type { NeartermSkillId } from '@/features/agent/neartermScenarios'

export type AgentContextTarget = {
  kind: 'task' | 'artifact' | 'evidence' | 'tool'
  id: string
}

export type AgentMessageHandoff = {
  conversationId: string
  content: string
  idempotencyKey: string
  status: 'submitting' | 'accepted' | 'failed'
  preferredSkillId?: NeartermSkillId | null
  boundTaskId?: string | null
}

export type SourcePreviewTarget = {
  notebookId: string
  sourceId: string
  /** Chunk ref to highlight, e.g. "S2.3" */
  highlightRef?: string | null
}

export type AddSourceMode = 'menu' | 'repo' | 'paper' | 'task' | 'url' | 'text' | 'file'
export type ResearchWorkspaceTab = 'summary' | 'experiments' | 'learning'
type ResearchWorkspaceBookmark = { tab: ResearchWorkspaceTab; targetId: string | null }

interface AgentUiState {
  sourcePreview: SourcePreviewTarget | null
  addSource: { notebookId: string; mode: AddSourceMode; intent?: 'review' | 'scout' | null } | null
  openSourcePreview: (target: SourcePreviewTarget) => void
  closeSourcePreview: () => void
  openAddSource: (notebookId: string, mode: AddSourceMode, intent?: 'review' | 'scout' | null) => void
  closeAddSource: () => void
  /** Discover-sources dialog (PLAN §4); goal prefill is optional. */
  discover: { notebookId: string; goal?: string } | null
  openDiscover: (notebookId: string, goal?: string) => void
  closeDiscover: () => void
  drafts: Record<string, string>
  researchWorkspace: Record<string, ResearchWorkspaceBookmark>
  saveResearchWorkspace: (id: string, bookmark: ResearchWorkspaceBookmark) => void
  handoffs: Record<string, AgentMessageHandoff>
  sidebarOpen: boolean
  contextDrawer: AgentContextTarget | null
  selectedSkillId: NeartermSkillId | null
  boundTaskId: string | null
  setDraft: (key: string, value: string) => void
  clearDraft: (key: string) => void
  beginHandoff: (handoff: AgentMessageHandoff) => void
  acceptHandoff: (conversationId: string) => void
  failHandoff: (conversationId: string) => void
  clearHandoff: (conversationId: string) => void
  setSidebarOpen: (open: boolean) => void
  openContext: (value: AgentContextTarget) => void
  closeContext: () => void
  setSelectedSkillId: (skillId: NeartermSkillId | null) => void
  setBoundTaskId: (taskId: string | null) => void
}

export const useAgentUiStore = create<AgentUiState>((set) => ({
  sourcePreview: null,
  addSource: null,
  openSourcePreview: (sourcePreview) => set({ sourcePreview }),
  closeSourcePreview: () => set({ sourcePreview: null }),
  openAddSource: (notebookId, mode, intent = null) => set({ addSource: { notebookId, mode, intent } }),
  closeAddSource: () => set({ addSource: null }),
  discover: null,
  openDiscover: (notebookId, goal) => set({ discover: { notebookId, goal } }),
  closeDiscover: () => set({ discover: null }),
  drafts: {},
  researchWorkspace: {},
  saveResearchWorkspace: (id, bookmark) =>
    set((state) => ({ researchWorkspace: { ...state.researchWorkspace, [id]: bookmark } })),
  handoffs: {},
  sidebarOpen: false,
  contextDrawer: null,
  selectedSkillId: null,
  boundTaskId: null,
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
  setSelectedSkillId: (selectedSkillId) => set({ selectedSkillId }),
  setBoundTaskId: (boundTaskId) => set({ boundTaskId }),
}))
