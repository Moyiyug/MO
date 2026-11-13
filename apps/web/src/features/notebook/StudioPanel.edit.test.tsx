import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import type { NotebookNote } from '@/types/notebook'

import { StudioPanel } from './StudioPanel'
import { StudioRail } from './NotebookRails'
import type { ChunkIndex } from './useChunkIndex'
import { useStudioGeneration } from './useStudioGeneration'

const { startMutate, updateMutate, toSourceMutate } = vi.hoisted(() => ({
  startMutate: vi.fn(), updateMutate: vi.fn(), toSourceMutate: vi.fn(),
}))

vi.mock('@/api/notebooks', () => ({
  useStartStudio: () => ({ mutate: startMutate, isPending: false, variables: undefined }),
  useCreateNote: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteNote: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateNote: () => ({ mutate: updateMutate, isPending: false, isError: false, error: null }),
  useNoteToSource: () => ({ mutate: toSourceMutate, isPending: false, isSuccess: false }),
  useNotebookRunBlocked: () => false,
  notebookErrorText: () => '标题没有保存。',
  downloadFile: vi.fn(),
  exportNotePath: () => '/export',
}))

const chunks: ChunkIndex = { byRef: {}, titleByPrefix: {}, sourceIdByPrefix: {} }

function note(extra: Partial<NotebookNote> = {}): NotebookNote {
  return {
    id: 'n1', notebook_id: 'nb', title: '我的笔记', content: '正文', origin: 'manual', kind: null, status: 'ready',
    evidence_ids: [], meta: null, created_at: '', updated_at: '',
    ...extra,
  } as unknown as NotebookNote
}

function renderPanel(openNoteId: string | null, setOpenNoteId?: (id: string | null) => void, notes = [note()]) {
  function Workspace() {
    const [id, setId] = useState(openNoteId)
    const generation = useStudioGeneration('nb', notes, 1, false, true)
    return (
    <StudioPanel
      notebookId="nb"
      notes={notes}
      generation={generation}
      enabledSources={1}
      chunks={chunks}
      onAsk={vi.fn()}
      onOpenRef={vi.fn()}
      onEvidence={vi.fn()}
      onResearch={vi.fn()}
      onOpenSettings={vi.fn()}
      openNoteId={id}
      setOpenNoteId={setOpenNoteId ?? setId}
    />)
  }
  return render(<Workspace />)
}

describe('studio note content editing', () => {
  it('retains custom focus and intent on a failed start and after visiting a note', async () => {
    const user = userEvent.setup()
    startMutate.mockClear()
    renderPanel(null)
    await user.click(screen.getByRole('button', { name: '定制学习指南' }))
    await user.type(screen.getByRole('textbox', { name: '学习材料重点' }), '比较检索方案')
    await user.selectOptions(screen.getByRole('combobox', { name: '组织方式' }), 'experiment')
    await user.click(screen.getByRole('button', { name: '生成' }))
    act(() => {
      const callbacks = startMutate.mock.calls[0][1]
      callbacks.onError(new Error('rejected'))
      callbacks.onSettled()
    })
    expect(screen.getByRole('textbox', { name: '学习材料重点' })).toHaveValue('比较检索方案')
    await user.click(screen.getByRole('button', { name: /^我的笔记/ }))
    await user.click(screen.getByRole('button', { name: '返回 Studio' }))
    expect(screen.getByRole('textbox', { name: '学习材料重点' })).toHaveValue('比较检索方案')
    expect(screen.getByRole('combobox', { name: '组织方式' })).toHaveValue('experiment')
    await user.click(screen.getByRole('button', { name: '生成' }))
    expect(startMutate.mock.calls.map(([payload]) => payload)).toEqual(Array(2).fill({
      notebookId: 'nb', kind: 'study_guide', focus: '比较检索方案', intent: 'experiment',
    }))
  })

  it('keeps an edit made after custom generation was submitted', async () => {
    const user = userEvent.setup()
    startMutate.mockClear()
    renderPanel(null)
    await user.click(screen.getByRole('button', { name: '定制学习指南' }))
    const field = screen.getByRole('textbox', { name: '学习材料重点' })
    await user.type(field, '初稿')
    await user.click(screen.getByRole('button', { name: '生成' }))
    await user.type(field, '与新条件')
    act(() => startMutate.mock.calls[0][1].onSuccess(note()))
    expect(screen.getByRole('textbox', { name: '学习材料重点' })).toHaveValue('初稿与新条件')
  })

  it('keeps the conversion locked while pending and after a lost response across reopening', async () => {
    const user = userEvent.setup()
    toSourceMutate.mockClear()
    renderPanel('n1')
    await user.click(screen.getByRole('button', { name: '转为来源' }))
    await user.click(screen.getByRole('button', { name: '返回 Studio' }))
    await user.click(screen.getByRole('button', { name: /^我的笔记/ }))
    expect(await screen.findByRole('button', { name: '正在转为来源…' })).toBeDisabled()
    act(() => toSourceMutate.mock.calls[0][1]?.onError(new TypeError('connection reset')))
    expect(screen.getByText('结果待核对')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '返回 Studio' }))
    await user.click(screen.getByRole('button', { name: /^我的笔记/ }))
    expect(await screen.findByRole('button', { name: '转为来源' })).toBeDisabled()
    expect(screen.getByText('结果待核对')).toBeInTheDocument()
    expect(toSourceMutate).toHaveBeenCalledTimes(1)
  })

  it('allows conversion again after the returned source is removed', async () => {
    const user = userEvent.setup()
    toSourceMutate.mockClear()
    const notes = [note()]
    function Workspace({ sourceSnapshot }: { sourceSnapshot?: { ids: string[]; updatedAt: number } }) {
      const [id, setId] = useState<string | null>('n1')
      const generation = useStudioGeneration('nb', notes, 1, false, true)
      return <StudioPanel notebookId="nb" notes={notes} generation={generation} enabledSources={1} chunks={chunks}
        onAsk={vi.fn()} onOpenRef={vi.fn()} onEvidence={vi.fn()} onResearch={vi.fn()} onOpenSettings={vi.fn()}
        openNoteId={id} setOpenNoteId={setId} {...{ sourceSnapshot }} />
    }
    const oldSnapshot = { ids: [], updatedAt: 1 }
    const view = render(<Workspace sourceSnapshot={oldSnapshot} />)
    await user.click(screen.getByRole('button', { name: '转为来源' }))
    act(() => toSourceMutate.mock.calls[0][1].onSuccess({ id: 'converted-1' }))
    expect(screen.getByRole('button', { name: '已转为来源' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: '返回 Studio' }))
    view.rerender(<Workspace sourceSnapshot={undefined} />)
    await user.click(screen.getByRole('button', { name: /^我的笔记/ }))
    expect(await screen.findByRole('button', { name: '已转为来源' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: '返回 Studio' }))
    view.rerender(<Workspace sourceSnapshot={{ ids: ['converted-1'], updatedAt: 2 }} />)
    await user.click(screen.getByRole('button', { name: /^我的笔记/ }))
    expect(await screen.findByRole('button', { name: '已转为来源' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: '返回 Studio' }))
    view.rerender(<Workspace sourceSnapshot={{ ids: [], updatedAt: 3 }} />)
    await user.click(screen.getByRole('button', { name: /^我的笔记/ }))
    const convert = await screen.findByRole('button', { name: '转为来源' })
    expect(convert).toBeEnabled()
    await user.click(convert)
    expect(toSourceMutate).toHaveBeenCalledTimes(2)
  })
  it('restores unsaved content after returning from Studio', async () => {
    const user = userEvent.setup()
    function Workspace() {
      const [id, setId] = useState<string | null>('n1')
      const notes = [note({ content: '' })]
      const generation = useStudioGeneration('nb', notes, 1, false, true)
      return <StudioPanel notebookId="nb" notes={notes} generation={generation} enabledSources={1} chunks={chunks}
        onAsk={vi.fn()} onOpenRef={vi.fn()} onEvidence={vi.fn()} onResearch={vi.fn()} onOpenSettings={vi.fn()}
        openNoteId={id} setOpenNoteId={setId} />
    }
    render(<Workspace />)
    await user.type(screen.getByRole('textbox', { name: '笔记内容' }), '本地草稿')
    await user.click(screen.getByRole('button', { name: '返回 Studio' }))
    await user.click(screen.getByRole('button', { name: /^我的笔记/ }))
    expect(await screen.findByRole('textbox', { name: '笔记内容' })).toHaveValue('本地草稿')
  })

  it('keeps a newer edit when an earlier save completes', async () => {
    const user = userEvent.setup()
    updateMutate.mockClear()
    renderPanel('n1', vi.fn(), [note({ content: '' })])
    const box = screen.getByRole('textbox', { name: '笔记内容' })
    await user.type(box, '旧稿')
    await user.click(screen.getByRole('button', { name: '保存' }))
    await user.type(box, '新内容')
    act(() => updateMutate.mock.calls[0][1].onSuccess())
    expect(screen.getByRole('textbox', { name: '笔记内容' })).toHaveValue('旧稿新内容')
    expect(screen.getByText('未保存的修改')).toBeInTheDocument()
  })
  it('sends an explicit experiment intent from Studio customization', async () => {
    const user = userEvent.setup()
    startMutate.mockClear()
    renderPanel(null)
    await user.click(screen.getByRole('button', { name: '定制学习指南' }))
    await user.selectOptions(screen.getByRole('combobox', { name: '组织方式' }), 'experiment')
    await user.click(screen.getByRole('button', { name: /^生成$/ }))
    expect(startMutate).toHaveBeenCalledWith({ notebookId: 'nb', kind: 'study_guide', focus: '', intent: 'experiment' }, expect.any(Object))
  })

  it('does not send the same Studio start twice while the first request is unsettled', () => {
    startMutate.mockClear()
    renderPanel(null)
    const start = screen.getByRole('button', { name: '生成学习指南' })
    fireEvent.click(start)
    fireEvent.click(start)
    expect(startMutate).toHaveBeenCalledTimes(1)
  })

  it('guards generation while expanding the rail before the first response', async () => {
    const user = userEvent.setup()
    startMutate.mockClear()
    function Workspace() {
      const [expanded, setExpanded] = useState(false)
      const generation = useStudioGeneration('nb', [], 1, false, true)
      return expanded
        ? <StudioPanel notebookId="nb" notes={[]} generation={generation} enabledSources={1} chunks={chunks} openNoteId={null}
            onAsk={vi.fn()} onOpenRef={vi.fn()} onEvidence={vi.fn()} onResearch={vi.fn()} onOpenSettings={vi.fn()} setOpenNoteId={vi.fn()} />
        : <StudioRail notebookId="nb" notes={[]} generation={generation} enabledSources={1} onExpand={() => setExpanded(true)} onOpenNote={vi.fn()} />
    }
    render(<Workspace />)
    await user.click(screen.getByRole('button', { name: '生成学习指南' }))
    await user.click(screen.getByRole('button', { name: '展开 Studio' }))
    await user.click(screen.getByRole('button', { name: '生成学习指南' }))
    expect(startMutate).toHaveBeenCalledTimes(1)
  })

  it('blocks all generation entry points until notes can be verified', async () => {
    const user = userEvent.setup()
    startMutate.mockClear()
    function Workspace({ notesVerified }: { notesVerified: boolean }) {
      const generation = useStudioGeneration('nb', [], 1, false, notesVerified)
      return <>
        <button type="button" onClick={() => generation.run('quiz')}>引导生成自测</button>
        <StudioRail notebookId="nb" notes={[]} generation={generation} enabledSources={1} onExpand={vi.fn()} onOpenNote={vi.fn()} />
        <StudioPanel notebookId="nb" notes={[]} generation={generation} enabledSources={1} chunks={chunks} openNoteId={null}
          onAsk={vi.fn()} onOpenRef={vi.fn()} onEvidence={vi.fn()} onResearch={vi.fn()} onOpenSettings={vi.fn()} setOpenNoteId={vi.fn()} />
      </>
    }
    const view = render(<Workspace notesVerified={false} />)
    await user.click(screen.getByRole('button', { name: '引导生成自测' }))
    expect(startMutate).not.toHaveBeenCalled()
    expect(screen.getAllByRole('button', { name: '生成学习指南' })[0]).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getAllByRole('button', { name: '生成学习指南' })[1]).toBeDisabled()
    view.rerender(<Workspace notesVerified />)
    expect(screen.getAllByRole('button', { name: '生成学习指南' })[1]).toBeEnabled()
  })

  it('keeps the note draft when cancelling and returning to editing', async () => {
    const user = userEvent.setup()
    renderPanel('n1', vi.fn(), [note({ content: '' })])
    const box = screen.getByRole('textbox', { name: '笔记内容' })
    await user.type(box, '尚未保存')
    await user.click(screen.getByRole('button', { name: '取消' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('丢弃未保存的修改')
    await user.click(screen.getByRole('button', { name: '继续编辑' }))
    expect(box).toHaveValue('尚未保存')
  })

  it('opens an empty manual note straight in the editor and saves the content', async () => {
    const user = userEvent.setup()
    updateMutate.mockClear()
    renderPanel('n1', vi.fn(), [note({ content: '' })])
    const box = screen.getByRole('textbox', { name: '笔记内容' })
    await user.type(box, '我的理解')
    await user.click(screen.getByRole('button', { name: '保存' }))
    expect(updateMutate).toHaveBeenCalledWith(
      { notebookId: 'nb', noteId: 'n1', content: '我的理解' },
      expect.anything(),
    )
  })

  it('edits an existing manual note from the menu', async () => {
    const user = userEvent.setup()
    renderPanel('n1')
    expect(screen.queryByRole('textbox', { name: '笔记内容' })).toBeNull()
    await user.click(screen.getByRole('button', { name: '更多操作' }))
    await user.click(await screen.findByText('编辑内容'))
    expect(screen.getByRole('textbox', { name: '笔记内容' })).toHaveValue('正文')
  })

  it('keeps Studio outputs read-only', async () => {
    const user = userEvent.setup()
    renderPanel('n1', vi.fn(), [note({ origin: 'studio', kind: 'study_guide' as never })])
    await user.click(screen.getByRole('button', { name: '更多操作' }))
    expect(screen.queryByText('编辑内容')).toBeNull()
  })
})
