import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { NotebookNote, NotebookSource } from '@/types/notebook'

const startMutate = vi.fn()
const createMutate = vi.fn()
vi.mock('@/api/notebooks', () => ({
  useStartStudio: () => ({ mutate: startMutate, isPending: false, variables: undefined }),
  useCreateNote: () => ({ mutate: createMutate, isPending: false }),
}))

const { SourcesRail, StudioRail } = await import('./NotebookRails')
const { useStudioGeneration } = await import('./useStudioGeneration')

function RailWorkspace({ notes, enabledSources, onOpenNote }: { notes: NotebookNote[]; enabledSources: number; onOpenNote: (id: string) => void }) {
  const generation = useStudioGeneration('nb', notes, enabledSources, false, true)
  return <StudioRail notebookId="nb" notes={notes} enabledSources={enabledSources} generation={generation} onExpand={vi.fn()} onOpenNote={onOpenNote} />
}

function source(id: string, title: string, enabled: boolean, kind: NotebookSource['kind'] = 'repo'): NotebookSource {
  return {
    id, notebook_id: 'nb', ref: 'S1', ordinal: 1, kind, title, status: 'ready', enabled, task_id: null, task_status: null,
    url: null, mime_type: null, char_count: 0, chunk_count: 0, error_message: null, created_at: '', updated_at: '',
  }
}

function note(id: string, title: string, extra: Partial<NotebookNote> = {}): NotebookNote {
  return { id, title, kind: null, origin: 'manual', status: 'ready', content: '', evidence_ids: [], updated_at: '', created_at: '', ...extra } as unknown as NotebookNote
}

beforeEach(() => {
  startMutate.mockReset()
  createMutate.mockReset()
})
afterEach(() => vi.useRealTimers())

describe('collapsed sources rail', () => {
  it('is an icon rail: expand, add, one icon per source, no vertical label text', async () => {
    const onExpand = vi.fn()
    const onAdd = vi.fn()
    const onOpenSource = vi.fn()
    const sources = [source('a', 'ultralytics/yolov5', true), source('b', 'Datawhale 教程', false, 'url')]
    render(<SourcesRail sources={sources} onExpand={onExpand} onAdd={onAdd} onOpenSource={onOpenSource} />)
    const rail = screen.getByRole('navigation', { name: '来源（已收起）' })
    expect(rail).not.toHaveTextContent('来源')
    await userEvent.click(screen.getByRole('button', { name: '展开来源栏' }))
    await userEvent.click(screen.getByRole('button', { name: '添加来源' }))
    expect(onExpand).toHaveBeenCalledTimes(1)
    expect(onAdd).toHaveBeenCalledTimes(1)

    const on = screen.getByRole('button', { name: 'ultralytics/yolov5（已勾选）' })
    const off = screen.getByRole('button', { name: 'Datawhale 教程（未勾选）' })
    expect(off).toHaveClass('is-off')
    expect(on).not.toHaveClass('is-off')
    await userEvent.click(off)
    expect(onOpenSource).toHaveBeenCalledWith(sources[1])
  })

  it('shows the source name in a tooltip beside the rail', () => {
    vi.useFakeTimers()
    render(<SourcesRail sources={[source('a', 'ultralytics/yolov5', true)]} onExpand={vi.fn()} onAdd={vi.fn()} onOpenSource={vi.fn()} />)
    fireEvent.pointerEnter(screen.getByRole('button', { name: 'ultralytics/yolov5（已勾选）' }))
    act(() => vi.advanceTimersByTime(300))
    const tip = screen.getByRole('tooltip')
    expect(tip).toHaveTextContent('ultralytics/yolov5')
    expect(tip).toHaveAttribute('data-side', 'right')
    expect(tip.parentElement).toBe(document.body)
  })
})

describe('collapsed Studio rail', () => {
  it('stacks the Studio tools, outputs and 添加笔记 as icons', async () => {
    const onOpenNote = vi.fn()
    const notes = [note('n1', '学习指南：yolov5', { kind: 'study_guide', origin: 'studio' }), note('n2', '新笔记')]
    render(<RailWorkspace notes={notes} enabledSources={1} onOpenNote={onOpenNote} />)
    expect(screen.getByRole('navigation', { name: 'Studio（已收起）' })).not.toHaveTextContent('Studio')
    for (const label of ['学习指南', '核心原理', '调用路径', '术语卡片', '常见问题', '代码自测']) {
      expect(screen.getByRole('button', { name: `生成${label}` })).toBeInTheDocument()
    }
    await userEvent.click(screen.getByRole('button', { name: '生成调用路径' }))
    expect(startMutate).toHaveBeenCalledWith({ notebookId: 'nb', kind: 'call_paths' }, expect.any(Object))

    await userEvent.click(screen.getByRole('button', { name: '打开 新笔记' }))
    expect(onOpenNote).toHaveBeenCalledWith('n2')

    await userEvent.click(screen.getByRole('button', { name: '添加笔记' }))
    expect(createMutate).toHaveBeenCalledTimes(1)
    const onSuccess = createMutate.mock.calls[0][1].onSuccess
    onSuccess({ id: 'n3' })
    expect(onOpenNote).toHaveBeenCalledWith('n3')
  })

  it('keeps tools inert without sources and explains why', async () => {
    render(<RailWorkspace notes={[]} enabledSources={0} onOpenNote={vi.fn()} />)
    const tool = screen.getByRole('button', { name: '生成学习指南' })
    expect(tool).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(tool)
    expect(startMutate).not.toHaveBeenCalled()
  })
})
