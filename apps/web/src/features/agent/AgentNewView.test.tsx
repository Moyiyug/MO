import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentNewView } from './AgentNewView'

describe('AgentNewView', () => {
  beforeEach(() => useAgentUiStore.setState({ drafts: {}, contextDrawer: null, sidebarOpen: false }))

  it('writes a suggestion only into the new conversation draft', async () => {
    const client = new QueryClient()
    useAgentUiStore.getState().setDraft('conversation-elsewhere', '保留我')
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter><AgentNewView /></MemoryRouter>
      </QueryClientProvider>,
    )

    await userEvent.click(screen.getByRole('button', { name: /比较技术路线/ }))

    expect(screen.getByLabelText('发送给 Agent')).toHaveValue('比较两个相关开源项目的技术路线、证据和复现风险。')
    expect(useAgentUiStore.getState().drafts['conversation-elsewhere']).toBe('保留我')
  })

  it('uses a readable hero with a horizontally safe content boundary', () => {
    const client = new QueryClient()
    const { container } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter><AgentNewView /></MemoryRouter>
      </QueryClientProvider>,
    )

    expect(screen.getByRole('heading', { name: '从问题出发，建立可追溯的研究路径。' })).toBeInTheDocument()
    expect(container.firstElementChild).toHaveClass(
      'h-full', 'min-h-0', 'overflow-x-hidden', 'overflow-y-auto', 'min-w-0',
    )
    expect(container.firstElementChild).not.toHaveClass('md:overflow-hidden')
    expect(container.firstElementChild).toHaveClass('min-[901px]:overflow-hidden')
    expect(container.querySelector('main')).toBeNull()
    expect(screen.getByText('01 / ROUTE')).toBeInTheDocument()
    expect(screen.getByText('02 / TEST')).toBeInTheDocument()
    expect(screen.getByText('03 / MAP')).toBeInTheDocument()
    expect(screen.getByTestId('agent-atlas-field')).toHaveAttribute('aria-hidden', 'true')
  })
})
