import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { api, MOError } from '@/api/client'
import type { ResearchBrief } from '@/types/researchBrief'

import { ResearchBriefPanel } from './ResearchBriefPanel'

vi.mock('@/api/client', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/client')>(),
  api: vi.fn(),
}))

const brief: ResearchBrief = {
  version: 1,
  updated_at: '2026-11-16T09:00:00Z',
  sections: [{ key: 'question', title: '研究问题', content: '原始问题', generated_content: '原始问题', edited: false }],
  markdown: '原始问题',
  evidence_ids: [],
  warnings: [],
}

it('keeps the local section draft after a conflict and explicitly retries against the latest version', async () => {
  const request = vi.mocked(api)
  request.mockReset()
  request.mockResolvedValueOnce(brief)
    .mockRejectedValueOnce(new MOError(409, 'conflict', 'conflict'))
    .mockResolvedValueOnce({ ...brief, version: 2 })
    .mockResolvedValueOnce({
      ...brief,
      version: 3,
      sections: [{ ...brief.sections[0], content: '我的问题', edited: true }],
    })

  render(<QueryClientProvider client={new QueryClient()}>
    <ResearchBriefPanel cid="c1" open archived={false} revision="0" onClose={() => undefined} />
  </QueryClientProvider>)

  fireEvent.click(await screen.findByRole('button', { name: '编辑研究问题' }))
  fireEvent.change(screen.getByRole('textbox', { name: '研究问题' }), { target: { value: '我的问题' } })
  fireEvent.click(screen.getByRole('button', { name: '保存' }))

  expect(await screen.findByText('简报已有更新，当前草稿已保留。')).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: '研究问题' })).toHaveValue('我的问题')
  fireEvent.click(await screen.findByRole('button', { name: '基于最新版本继续编辑' }))
  fireEvent.click(screen.getByRole('button', { name: '保存' }))

  await waitFor(() => expect(screen.queryByRole('textbox', { name: '研究问题' })).not.toBeInTheDocument())
  expect(screen.getByText('我的问题')).toBeInTheDocument()
  expect(request).toHaveBeenLastCalledWith('/api/proposals/c1/brief', {
    method: 'PATCH',
    body: JSON.stringify({ base_version: 2, sections: { question: '我的问题' } }),
  })
})

it('refreshes the saved brief when the project changes and keeps the open editor draft', async () => {
  const request = vi.mocked(api)
  request.mockReset()
  request.mockResolvedValueOnce(brief).mockResolvedValueOnce({
    ...brief,
    version: 2,
    warnings: ['已有新的实验记录'],
  })
  const queryClient = new QueryClient()
  const panel = (revision: string) => <QueryClientProvider client={queryClient}>
    <ResearchBriefPanel cid="c1" open archived={false} revision={revision} onClose={() => undefined} />
  </QueryClientProvider>
  const { rerender } = render(panel('0'))
  fireEvent.click(await screen.findByRole('button', { name: '编辑研究问题' }))
  fireEvent.change(screen.getByRole('textbox', { name: '研究问题' }), { target: { value: '编辑中的问题' } })

  rerender(panel('1'))

  expect(await screen.findByText('已有新的实验记录')).toBeInTheDocument()
  expect(screen.getByRole('textbox', { name: '研究问题' })).toHaveValue('编辑中的问题')
  expect(request).toHaveBeenLastCalledWith('/api/proposals/c1/brief/refresh', { method: 'POST' })
})
