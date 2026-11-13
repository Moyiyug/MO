import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { NotebookNote } from '@/types/notebook'

import { StudioPanel } from './StudioPanel'
import type { ChunkIndex } from './useChunkIndex'
import { useStudioGeneration } from './useStudioGeneration'

const { updateMutate } = vi.hoisted(() => ({ updateMutate: vi.fn() }))

vi.mock('@/api/notebooks', () => ({
  useStartStudio: () => ({ mutate: vi.fn(), isPending: false, variables: undefined }),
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
      openNoteId={openNoteId}
      setOpenNoteId={setOpenNoteId}
    />)
  }
  return render(<Workspace />)
}

describe('studio note titles', () => {
  it('exposes a rename action and retains the title draft on blur and failed save', async () => {
    const user = userEvent.setup()
    updateMutate.mockClear()
    renderPanel('n1')
    await user.click(screen.getByRole('button', { name: '更多操作' }))
    await user.click(screen.getByRole('menuitem', { name: '重命名' }))
    const input = screen.getByRole('textbox', { name: '笔记标题' })
    await user.clear(input)
    await user.type(input, '重命名草稿')
    fireEvent.keyDown(input, { key: 'Enter', keyCode: 229 })
    fireEvent.blur(input)
    expect(updateMutate).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: '保存标题' }))
    expect(updateMutate).toHaveBeenCalledTimes(1)
    act(() => updateMutate.mock.calls[0][1].onError(new Error('private detail')))
    expect(screen.getByRole('alert')).toHaveTextContent('标题没有保存')
    expect(input).toHaveValue('重命名草稿')
    await user.click(screen.getByRole('button', { name: '保存标题' }))
    expect(updateMutate).toHaveBeenCalledTimes(2)
  })
  it('renames a note card on double-click and does not open it', async () => {
    const user = userEvent.setup()
    const setOpenNoteId = vi.fn()
    renderPanel(null, setOpenNoteId)

    await user.dblClick(screen.getByText('我的笔记'))
    const input = screen.getByRole('textbox', { name: '笔记标题' })
    await user.clear(input)
    await user.type(input, '改名后的笔记{Enter}')

    expect(updateMutate).toHaveBeenCalledWith(
      { notebookId: 'nb', noteId: 'n1', title: '改名后的笔记' },
      expect.any(Object),
    )
    await new Promise((resolve) => setTimeout(resolve, 350))
    expect(setOpenNoteId).not.toHaveBeenCalled()
  })

  it('opens the note from the row without using an edit action', async () => {
    const user = userEvent.setup()
    const setOpenNoteId = vi.fn()
    const list = renderPanel(null, setOpenNoteId)
    await user.click(screen.getByText(/笔记 ·/))
    expect(setOpenNoteId).toHaveBeenCalledWith('n1')
    list.unmount()

    renderPanel('n1')
    await user.click(screen.getByRole('button', { name: '更多操作' }))
    expect(screen.queryByRole('menuitem', { name: '编辑' })).toBeNull()
    await user.dblClick(screen.getByRole('heading', { name: '我的笔记' }))
    expect(screen.getByRole('textbox', { name: '笔记标题' })).toBeInTheDocument()
  })
})
