import { beforeEach, describe, expect, it } from 'vitest'

import { useAgentUiStore } from './agentUiStore'

describe('agentUiStore', () => {
  beforeEach(() => {
    useAgentUiStore.setState({
      drafts: {},
      sidebarOpen: false,
      contextDrawer: null,
    })
  })

  it('isolates drafts for the new route and each conversation', () => {
    const { setDraft, clearDraft } = useAgentUiStore.getState()

    setDraft('new', 'Start a survey')
    setDraft('conversation-1', 'Continue the survey')

    expect(useAgentUiStore.getState().drafts).toEqual({
      new: 'Start a survey',
      'conversation-1': 'Continue the survey',
    })

    clearDraft('new')

    expect(useAgentUiStore.getState().drafts).toEqual({
      'conversation-1': 'Continue the survey',
    })
  })

  it('stores only local panel preferences', () => {
    const { setSidebarOpen, openContext, closeContext } = useAgentUiStore.getState()

    setSidebarOpen(true)
    openContext({ kind: 'evidence', id: 'evidence-1' })

    expect(useAgentUiStore.getState()).toMatchObject({
      sidebarOpen: true,
      contextDrawer: { kind: 'evidence', id: 'evidence-1' },
    })

    closeContext()
    expect(useAgentUiStore.getState().contextDrawer).toBeNull()
  })
})
