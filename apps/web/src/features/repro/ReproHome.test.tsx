import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ create: vi.fn(), preview: vi.fn(), importSource: vi.fn(), reset: vi.fn() }))
vi.mock('@/api/repro', () => ({
  useReproRuns: () => ({ data: { items: [], workspace_root_configured: true } }),
  useCreateRepro: () => ({ mutateAsync: mocks.create, isPending: false }),
  usePreviewReproSource: () => ({ mutate: mocks.preview, reset: mocks.reset, isPending: false,
    data: { preview_id: 'p1', display_name: '实验 仓库', manifest_hash: 'h1', total_bytes: 42, entries: [{ path: 'README.md', type: 'file' }] } }),
  useImportReproSource: () => ({ mutateAsync: mocks.importSource, isPending: false }),
}))
vi.mock('./RootRepair', () => ({ RootRepair: () => null }))
import { ReproHome } from './ReproHome'

beforeEach(() => {
  vi.clearAllMocks()
  mocks.importSource.mockResolvedValue({ source_id: 's1' })
  mocks.create.mockResolvedValue({ id: 'r1' })
})

it('previews a host directory, then imports the reviewed snapshot and requests a plan', async () => {
  render(<MemoryRouter><ReproHome /></MemoryRouter>)
  fireEvent.click(screen.getByRole('radio', { name: '本机目录' }))
  fireEvent.change(screen.getByLabelText('服务主机上的目录'), { target: { value: 'D:/实验 仓库' } })
  fireEvent.click(screen.getByRole('button', { name: '预览来源' }))
  expect(mocks.preview).toHaveBeenCalledWith({ path: 'D:/实验 仓库' })
  fireEvent.click(screen.getByRole('button', { name: '导入并生成计划' }))
  await waitFor(() => expect(mocks.create).toHaveBeenCalled())
  expect(mocks.importSource).toHaveBeenCalledWith({ preview_id: 'p1', manifest_hash: 'h1' })
  expect(mocks.create.mock.calls[0][0]).toMatchObject({ source_id: 's1', mode: 'reproduce' })
  expect(mocks.create.mock.calls[0][0]).not.toHaveProperty('repo_url')
})

it('invalidates the reviewed preview when the source changes', () => {
  render(<MemoryRouter><ReproHome /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText('仓库地址'), { target: { value: 'https://github.com/example/another' } })
  expect(mocks.reset).toHaveBeenCalled()
})
