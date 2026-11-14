import { useState } from 'react'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { GlobalShell } from '@/app/layouts/GlobalShell'
import { NodeStatusBadge, TaskStatusBadge } from '@/components/common/StatusBadge'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { ApprovalCard } from '@/features/agent/components/ApprovalCard'
import type { ApprovalCardModel } from '@/features/agent/presentationModels'
import { WelcomeView } from '@/features/welcome/WelcomeView'
import styles from '@/index.css?raw'

// JSDOM has no viewport observer. Exercise the accessible page without visual effects.
vi.mock('motion/react', async (importOriginal) => ({
  ...await importOriginal<typeof import('motion/react')>(),
  useInView: () => false,
}))

vi.mock('@/api/conversations', () => ({
  useDecideConversationApproval: () => ({
    isPending: false,
    mutateAsync: vi.fn(),
  }),
}))

const waitingApproval: ApprovalCardModel = {
  approvalId: 'approval-accessibility',
  conversationId: 'conversation-accessibility',
  status: 'waiting_user',
  reason: '需要执行受控研究步骤',
  impact: '可能推进固定研究任务',
  requiredAction: '请选择批准或拒绝',
  risk: 'high',
}

const featureSources = import.meta.glob<string>(
  '../features/**/*.{ts,tsx}',
  { eager: true, query: '?raw', import: 'default' },
)

function EmptyScene() {
  return null
}

function DrawerHarness() {
  const [open, setOpen] = useState(false)

  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        打开详情
      </button>
      <SupportingDrawer
        open={open}
        onClose={() => setOpen(false)}
        title="研究详情"
      >
        <a href="#evidence">查看证据</a>
      </SupportingDrawer>
    </>
  )
}

afterEach(() => {
  vi.useRealTimers()
})

describe('application accessibility contract', () => {
  it('reserves the single main landmark for GlobalShell', () => {
    const offenders = Object.entries(featureSources)
      .filter(([path]) => !/\.(test|spec)\./.test(path))
      .filter(([, source]) => /<main\b/.test(source))
      .map(([path]) => path)

    expect(offenders).toEqual([])
  })

  it('provides a focusable skip target and complete DOM Welcome actions without Canvas', () => {
    const router = createMemoryRouter(
      [
        {
          path: '/',
          element: <GlobalShell />,
          children: [
            { index: true, element: <WelcomeView Scene={EmptyScene} /> },
          ],
        },
      ],
      { initialEntries: ['/'] },
    )

    render(<RouterProvider router={router} />)

    expect(screen.getByRole('link', { name: '跳到主要内容' })).toHaveAttribute(
      'href',
      '#main-content',
    )
    expect(screen.getAllByRole('banner')).toHaveLength(1)
    expect(screen.getByRole('navigation', { name: '全局导航' })).toBeInTheDocument()
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main-content')
    expect(screen.getByRole('main')).toHaveAttribute('tabindex', '-1')
    expect(screen.getByRole('heading', { level: 1, name: /把好奇，\s*变成发现。/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '开始 Agent 对话' })).toHaveAttribute(
      'href',
      '/agent/new',
    )
    expect(screen.getByRole('link', { name: '新建研究任务' })).toHaveAttribute(
      'href',
      '/tasks/new',
    )
    expect(document.querySelector('canvas')).not.toBeInTheDocument()
  })

  it('moves focus into drawers, closes with Escape, and restores the trigger', () => {
    vi.useFakeTimers()
    render(<DrawerHarness />)

    const trigger = screen.getByRole('button', { name: '打开详情' })
    trigger.focus()
    fireEvent.click(trigger)

    const drawer = screen.getByRole('dialog', { name: '研究详情' })
    expect(drawer).toHaveAttribute('aria-modal', 'true')
    act(() => vi.advanceTimersByTime(100))
    expect(within(drawer).getByRole('button', { name: '关闭' })).toHaveFocus()

    fireEvent.keyDown(document, { key: 'Escape' })

    expect(screen.queryByRole('dialog', { name: '研究详情' })).not.toBeInTheDocument()
    expect(trigger).toHaveFocus()
  })

  it('names approval actions and exposes status with text rather than color alone', () => {
    render(
      <>
        <ApprovalCard approval={waitingApproval} />
        <TaskStatusBadge status="EXECUTING" />
        <NodeStatusBadge status="waiting_user" />
      </>,
    )

    const approval = screen.getByRole('region', { name: '等待审批' })
    expect(within(approval).getByRole('button', { name: '批准' })).toBeEnabled()
    expect(within(approval).getByRole('button', { name: '拒绝' })).toBeEnabled()
    expect(approval).toHaveClass('motion-reduce:transition-none')
    expect(screen.getByLabelText('任务状态：执行中')).toHaveTextContent('执行中')
    expect(screen.getByLabelText('节点状态：等待你确认')).toHaveTextContent(
      '等待你确认',
    )
    expect(styles).toMatch(/@media \(prefers-reduced-motion: reduce\)/)
    expect(styles).toContain('animation-duration: 0.01ms !important')
    expect(styles).toContain('transition-duration: 0.01ms !important')
  })
})
