import { renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { TaskStatus } from '@/types'

import { useReportReadyNotice } from './useReportReadyNotice'

vi.mock('sonner', () => ({ toast: { success: vi.fn() } }))

function wrapper({ children }: { children: ReactNode }) {
  return <MemoryRouter>{children}</MemoryRouter>
}

describe('useReportReadyNotice', () => {
  beforeEach(() => {
    vi.mocked(toast.success).mockClear()
    vi.unstubAllGlobals()
  })

  it('toasts once when execution becomes a report draft', () => {
    const { rerender } = renderHook(
      ({ status }: { status: TaskStatus }) => useReportReadyNotice('task-1', status, '/tasks/task-1/report'),
      { wrapper, initialProps: { status: 'EXECUTING' } },
    )

    rerender({ status: 'REPORT_DRAFT' })

    expect(toast.success).toHaveBeenCalledTimes(1)
    expect(toast.success).toHaveBeenCalledWith('报告草稿已生成', expect.objectContaining({
      description: '可以开始阅读了',
      action: expect.objectContaining({ label: '查看报告' }),
    }))
  })

  it('stays quiet when the page opens on an existing draft', () => {
    renderHook(() => useReportReadyNotice('task-1', 'REPORT_DRAFT', '/tasks/task-1/report'), { wrapper })
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('does not create a browser notification unless permission is already granted', () => {
    const NotificationMock = vi.fn()
    vi.stubGlobal('Notification', Object.assign(NotificationMock, { permission: 'default' }))
    const { rerender } = renderHook(
      ({ status }: { status: TaskStatus }) => useReportReadyNotice('task-1', status, '/tasks/task-1/report'),
      { wrapper, initialProps: { status: 'EXECUTING' } },
    )

    rerender({ status: 'REPORT_DRAFT' })

    expect(NotificationMock).not.toHaveBeenCalled()
  })
})
