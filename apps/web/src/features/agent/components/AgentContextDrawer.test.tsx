import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useEvidence } from '@/api/evidence'
import { useTask } from '@/api/tasks'
import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentContextDrawer } from './AgentContextDrawer'

vi.mock('@/api/evidence', () => ({ useEvidence: vi.fn() }))
vi.mock('@/api/tasks', () => ({ useTask: vi.fn() }))

describe('AgentContextDrawer', () => {
  beforeEach(() => {
    useAgentUiStore.setState({ drafts: {}, contextDrawer: null, sidebarOpen: false })
    vi.mocked(useTask).mockReturnValue({ data: undefined, isLoading: false, isError: false, refetch: vi.fn() } as never)
    vi.mocked(useEvidence).mockReturnValue({ data: [], isLoading: false, isError: false, refetch: vi.fn() } as never)
  })

  it('selects evidence through the existing task evidence query and builds a canonical link', () => {
    useAgentUiStore.getState().openContext({ kind: 'evidence', id: 'evidence/1' })
    vi.mocked(useEvidence).mockReturnValue({
      data: [{ id: 'evidence/1', task_id: 'task/1', source_type: 'repo_file', source_uri: 'redacted', locator: null, quote_or_summary: '公开摘要', strength: 'strong', material_type: null, used_by: [], created_at: '2026-07-13T00:00:00Z' }],
      isLoading: false, isError: false, refetch: vi.fn(),
    } as never)

    render(<MemoryRouter><AgentContextDrawer evidenceTaskIds={{ 'evidence/1': 'task/1' }} /></MemoryRouter>)

    expect(useEvidence).toHaveBeenCalledWith('task/1', true)
    expect(screen.getByText('公开摘要')).toBeInTheDocument()
    expect(screen.getByText('证据强度：强证据')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('证据强度：strong')
    expect(screen.getByRole('link', { name: /在任务中查看证据/ })).toHaveAttribute(
      'href', '/tasks/task%2F1/evidence#evidence-evidence%2F1',
    )
  })

  it('uses centralized task status copy instead of exposing the enum', () => {
    useAgentUiStore.getState().openContext({ kind: 'task', id: 'task-1' })
    vi.mocked(useTask).mockReturnValue({
      data: {
        task_id: 'task-1', goal: '评估研究路线', status: 'EXECUTING', repo_urls: [],
        paper_urls: [], output_language: 'zh', template: null,
        permissions: { allow_web_search: false, allow_repo_clone: false, allow_smoke_test: false, allow_dependency_install: false, has_gpu: false, max_runtime_minutes: 30 },
        created_at: '2026-07-13T00:00:00Z',
      },
      isLoading: false, isError: false, refetch: vi.fn(),
    } as never)
    render(<MemoryRouter><AgentContextDrawer /></MemoryRouter>)

    expect(screen.getByText('服务端状态：执行中')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('EXECUTING')
  })

  it('keeps a drawer query failure local and restores focus after close', async () => {
    const refetch = vi.fn()
    vi.mocked(useTask).mockReturnValue({ data: undefined, isLoading: false, isError: true, refetch } as never)
    const trigger = document.createElement('button')
    trigger.textContent = '打开上下文'
    document.body.appendChild(trigger)
    trigger.focus()
    useAgentUiStore.getState().openContext({ kind: 'task', id: 'task-1' })

    render(<MemoryRouter><AgentContextDrawer /></MemoryRouter>)

    expect(screen.getByRole('alert')).toHaveTextContent('对话仍可继续查看')
    await userEvent.click(screen.getByRole('button', { name: '重试' }))
    expect(refetch).toHaveBeenCalledOnce()
    await userEvent.click(screen.getByRole('button', { name: '关闭' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
    trigger.remove()
  })

  it('does not expose raw artifact or tool payloads', () => {
    useAgentUiStore.getState().openContext({ kind: 'tool', id: '/private/tool?token=secret' })
    render(<MemoryRouter><AgentContextDrawer /></MemoryRouter>)

    expect(screen.getByText(/不展示原始参数或返回 JSON/)).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('/private/tool')
    expect(document.body).not.toHaveTextContent('secret')
  })

  it('keeps artifact context explicit and offers only a safe canonical workspace link', () => {
    useAgentUiStore.getState().openContext({ kind: 'artifact', id: 'artifact/private' })
    render(<MemoryRouter><AgentContextDrawer /></MemoryRouter>)

    expect(screen.getByText(/不会推测或渲染未知产物内容/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '打开任务工作台' })).toHaveAttribute('href', '/tasks')
    expect(document.body).not.toHaveTextContent('artifact/private')
  })
})
