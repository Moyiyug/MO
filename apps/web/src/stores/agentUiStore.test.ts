import { beforeEach, describe, expect, it } from 'vitest'

import { useAgentUiStore } from './agentUiStore'

describe('agentUiStore', () => {
  beforeEach(() => {
    useAgentUiStore.setState({
      drafts: {},
      handoffs: {},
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

  it('tracks a first-message handoff only for its conversation', () => {
    const { beginHandoff, acceptHandoff, failHandoff, clearHandoff } =
      useAgentUiStore.getState()

    beginHandoff({
      conversationId: 'conversation-1',
      content: 'Compare the evidence',
      idempotencyKey: 'message:key-1',
      status: 'submitting',
    })
    beginHandoff({
      conversationId: 'conversation-2',
      content: 'Design an experiment',
      idempotencyKey: 'message:key-2',
      status: 'submitting',
    })

    acceptHandoff('conversation-1')
    failHandoff('conversation-2')

    expect(useAgentUiStore.getState().handoffs).toMatchObject({
      'conversation-1': { status: 'accepted' },
      'conversation-2': { status: 'failed' },
    })

    clearHandoff('conversation-1')
    expect(useAgentUiStore.getState().handoffs['conversation-1']).toBeUndefined()
    expect(useAgentUiStore.getState().handoffs['conversation-2']).toMatchObject({
      status: 'failed',
    })
  })

  it('ignores handoff updates for an unknown conversation', () => {
    const { acceptHandoff, failHandoff, clearHandoff } = useAgentUiStore.getState()

    acceptHandoff('missing')
    failHandoff('missing')
    clearHandoff('missing')

    expect(useAgentUiStore.getState().handoffs).toEqual({})
  })
})
