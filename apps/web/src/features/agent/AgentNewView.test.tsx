import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentNewView } from './AgentNewView'

vi.mock('@/api/tasks', () => ({
  useTasks: () => ({
    data: [
      {
        task_id: 'df725aab8de048f0918deee08288a847',
        goal: '验收用任务',
        status: 'REPORT_DRAFT',
        repo_urls: [],
        paper_urls: [],
        output_language: 'zh',
        template: null,
        permissions: {},
        created_at: '2026-01-01T00:00:00Z',
        updated_at: '2026-01-01T00:00:00Z',
      },
    ],
    isError: false,
  }),
}))

describe('AgentNewView', () => {
  beforeEach(() =>
    useAgentUiStore.setState({
      drafts: {},
      contextDrawer: null,
      sidebarOpen: false,
      selectedSkillId: null,
      boundTaskId: null,
    }),
  )

  it('writes a near-term scenario into the new conversation draft and selects the skill', async () => {
    const client = new QueryClient()
    useAgentUiStore.getState().setDraft('conversation-elsewhere', '保留我')
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter><AgentNewView /></MemoryRouter>
      </QueryClientProvider>,
    )

    await userEvent.click(screen.getByRole('button', { name: /报告问答/ }))

    expect(screen.getByLabelText('发送给 Agent')).toHaveValue(
      '请基于任务 （请先在下方选择任务） 的报告与证据账本回答：为什么报告会给出当前结论？请用 [E01] 形式引用证据；没有证据的部分请明确标成「推断」。',
    )
    expect(useAgentUiStore.getState().drafts['conversation-elsewhere']).toBe('保留我')
    expect(useAgentUiStore.getState().selectedSkillId).toBe('evidence-qa')
  })

  it('uses a readable hero with near-term scenario chips', () => {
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
    expect(screen.getByText('01 / QA')).toBeInTheDocument()
    expect(screen.getByText('02 / REVIEW')).toBeInTheDocument()
    expect(screen.getByText('03 / FILL')).toBeInTheDocument()
    expect(screen.getByText('04 / NEW')).toBeInTheDocument()
    expect(screen.getByTestId('agent-atlas-field')).toHaveAttribute('aria-hidden', 'true')
  })
})
