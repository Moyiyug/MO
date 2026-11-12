import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { NotebookNote } from '@/types/notebook'

import { StudioPanel } from './StudioPanel'
import type { ChunkIndex } from './useChunkIndex'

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
  return render(
    <StudioPanel
      notebookId="nb"
      notes={notes}
      enabledSources={1}
      chunks={chunks}
      onAsk={vi.fn()}
      onOpenRef={vi.fn()}
      onEvidence={vi.fn()}
      onResearch={vi.fn()}
      onOpenSettings={vi.fn()}
      openNoteId={openNoteId}
      setOpenNoteId={setOpenNoteId}
    />,
  )
}

describe('studio note content editing', () => {
  it('sends an explicit experiment intent from Studio customization', async () => {
    const user = userEvent.setup()
    startMutate.mockClear()
    renderPanel(null)
    await user.click(screen.getByRole('button', { name: '定制学习指南' }))
    await user.selectOptions(screen.getByRole('combobox', { name: '组织方式' }), 'experiment')
    await user.click(screen.getByRole('button', { name: /^生成$/ }))
    expect(startMutate).toHaveBeenCalledWith({ notebookId: 'nb', kind: 'study_guide', focus: '', intent: 'experiment' })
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
