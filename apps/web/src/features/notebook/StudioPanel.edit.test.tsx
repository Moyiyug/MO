import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import type { NotebookNote } from '@/types/notebook'

import { StudioPanel } from './StudioPanel'
import { StudioRail } from './NotebookRails'
import type { ChunkIndex } from './useChunkIndex'
import { useStudioGeneration } from './useStudioGeneration'

const { startMutate, updateMutate } = vi.hoisted(() => ({ startMutate: vi.fn(), updateMutate: vi.fn() }))

vi.mock('@/api/notebooks', () => ({
  useStartStudio: () => ({ mutate: startMutate, isPending: false, variables: undefined }),
  useCreateNote: () => ({ mutate: vi.fn(), isPending: false }),
  useDeleteNote: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateNote: () => ({ mutate: updateMutate, isPending: false, isError: false, error: null }),
  useNoteToSource: () => ({ mutate: vi.fn(), isPending: false, isSuccess: false }),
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

function renderPanel(openNoteId: string | null, setOpenNoteId = vi.fn(), notes = [note()]) {
  function Workspace() {
    const generation = useStudioGeneration('nb', notes, 1, false)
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
      openNoteId={openNoteId}
      setOpenNoteId={setOpenNoteId}
    />)
  }
  return render(<Workspace />)
}

describe('studio note content editing', () => {
  it('restores unsaved content after returning from Studio', async () => {
    const user = userEvent.setup()
    function Workspace() {
      const [id, setId] = useState<string | null>('n1')
      const notes = [note({ content: '' })]
      const generation = useStudioGeneration('nb', notes, 1, false)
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
      const generation = useStudioGeneration('nb', [], 1, false)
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
