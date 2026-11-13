import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useState } from 'react'

import { MessageTimeline } from '@/features/agent/components/MessageTimeline'
import type { ConversationMessage } from '@/types/agent'
import type { NotebookNote, QuizItem } from '@/types/notebook'
import { notebookKeys } from '@/api/notebooks'
import { StudioPanel } from './StudioPanel'
import { useStudioGeneration } from './useStudioGeneration'
import { glossaryReviewRequest } from './glossary'

import { NotebookMarkdown } from './NotebookMarkdown'
import { maskTaskIds, notebookTitle, relativeTime, taskStatusLabel } from './notebookText'
import { isCorrect } from './quizScore'
import { QuizView } from './QuizView'
import type { ChunkIndex } from './useChunkIndex'

const TASK = 'df725aab8de048f0918deee08288a847'

function message(id: string, seq: number, role: ConversationMessage['role'], content: string, extra: Partial<ConversationMessage> = {}): ConversationMessage {
  return {
    id, conversation_id: 'nb-1', seq, role, content, turn_id: null, tool_call_id: null, task_id: null,
    evidence_ids: [], idempotency_key: null, input_fingerprint: null, created_at: '2026-10-20T00:00:00Z', ...extra,
  }
}

const chunks: ChunkIndex = {
  byRef: {
    'S1.2': {
      ref: 'S1.2', sourceId: 'src-1', sourceTitle: 'ultralytics/yolov5', sourceKind: 'repo',
      text: 'def forward(self, x):\n    return self._forward_once(x)',
      meta: { path: 'models/yolo.py', start_line: 120, end_line: 140, symbol: 'DetectionModel.forward' },
    },
  },
  titleByPrefix: { S1: 'ultralytics/yolov5' },
  sourceIdByPrefix: { S1: 'src-1' },
}

describe('notebook text helpers', () => {
  it('never shows raw task ids: uses the title, or a neutral word', () => {
    expect(maskTaskIds(`审阅 ${TASK} 的报告`, { [TASK]: 'YOLOv5 检测流程' })).toBe('审阅 「YOLOv5 检测流程」 的报告')
    expect(maskTaskIds(`审阅 ${TASK}`)).toBe('审阅 该任务')
    expect(notebookTitle('  ')).toBe('未命名笔记本')
    expect(notebookTitle('read /private/x token=abc')).toBe('笔记本名称无法安全显示')
    expect(taskStatusLabel(null)).toBe('未知状态')
  })

  it('formats relative times in Chinese', () => {
    const now = new Date('2026-10-20T12:00:00Z')
    expect(relativeTime('2026-10-20T11:59:30Z', now)).toBe('刚刚')
    expect(relativeTime('2026-10-20T11:00:00Z', now)).toBe('1 小时前')
    expect(relativeTime('bad', now)).toBe('—')
  })
})

describe('source citations', () => {
  it('copies Markdown code literally while decorating the same markers in prose', async () => {
    const user = userEvent.setup()
    const writeText = vi.spyOn(navigator.clipboard, 'writeText')
    const code = 'print("[S1.2] [E01] （待核实） 「推断」")'
    const content = ['文字 [S1.2] 和 [E01]（待核实）。', '', '`[S1.2]（待核实）`', '', '```python', code, '```'].join('\n')
    try {
      render(<NotebookMarkdown content={content} chunks={chunks} evidenceIds={['evidence-1']} />)
      expect(screen.getByRole('link', { name: /S1\.2/ })).toBeInTheDocument()
      expect(screen.getByRole('link', { name: /证据 1/ })).toBeInTheDocument()
      expect(screen.getByText('（待核实）').tagName).toBe('STRONG')
      expect(screen.getByText('[S1.2]（待核实）').tagName).toBe('CODE')
      await user.click(screen.getByRole('button', { name: '复制代码' }))
      expect(writeText).toHaveBeenCalledWith(code)
    } finally {
      writeText.mockRestore()
    }
  })

  it('preserves opening indentation and still redacts sensitive lines before decoration', () => {
    const content = '    print("[S1.2]")  \n\n正常说明 [S1.2]。\n\n```\npath = "/workspace/project/.env"\n```'
    const { container } = render(<NotebookMarkdown content={content} chunks={chunks} />)
    const [indented, sensitive] = container.querySelectorAll('pre > code')
    expect(indented.textContent).toBe('print("[S1.2]")  \n')
    expect(sensitive).toHaveTextContent('无法安全展示')
    expect(container).not.toHaveTextContent('/workspace/project/.env')
    expect(screen.getByRole('link', { name: /S1\.2/ })).toBeInTheDocument()
  })

  it('uses the same answer presentation during streaming and keeps verification outside the live text', () => {
    const content = '## 小节\n\n一段 **说明** [S1.2]。\n\n- `word`\n- 再提 `word`'
    const { container } = render(
      <>
        <NotebookMarkdown content={content} chunks={chunks} pending />
        <NotebookMarkdown content={content} chunks={chunks} onSourceRef={vi.fn()} />
      </>,
    )
    const [pending, final] = container.querySelectorAll('.m3-reading')
    expect(pending.querySelector('a[href^="#cite-"]')).toBeNull()
    expect(pending.querySelector('.mo-cite')).toHaveTextContent('S1.2')
    expect(final.querySelector('.mo-cite a')).toHaveTextContent('S1.2')
    expect(pending.querySelector('ul')?.outerHTML).toBe(final.querySelector('ul')?.outerHTML)
  })

  it('expands citation lists and links only known sources', () => {
    const { container } = render(<NotebookMarkdown content="见 [S1.2, S1.3] 与 [S9.1]" chunks={chunks} />)
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual(['#cite-src-S1.2', '#cite-src-S1.3'])
    expect(container).toHaveTextContent('[S9.1]')
  })

  it('opens the cited chunk on click and does not preview it on hover', async () => {
    const onSourceRef = vi.fn()
    render(<NotebookMarkdown content="前向入口在 DetectionModel.forward [S1.2]。" chunks={chunks} onSourceRef={onSourceRef} />)
    const badge = screen.getByRole('link', { name: /S1\.2/ })
    fireEvent.mouseOver(badge)
    expect(screen.queryByRole('tooltip')).toBeNull()
    expect(document.querySelector('.mo-cite-preview')).toBeNull()
    await userEvent.click(badge)
    expect(onSourceRef).toHaveBeenCalledWith('S1.2')
  })

  it('keeps the original citation anchor focused across workspace rerenders', () => {
    const content = '前向入口在 DetectionModel.forward [S1.2]。'
    const view = render(<NotebookMarkdown content={content} chunks={chunks} onSourceRef={vi.fn()} />)
    const anchor = screen.getByRole('link', { name: /S1\.2/ })
    anchor.focus()
    view.rerender(<NotebookMarkdown content={content} chunks={{ ...chunks }} onSourceRef={vi.fn()} />)
    expect(screen.getByRole('link', { name: /S1\.2/ })).toBe(anchor)
    expect(anchor).toHaveFocus()
  })
})

describe('code quiz scoring', () => {
  const base = { id: 'q1', question: 'Q', explanation: '', refs: [] } as unknown as QuizItem
  it('normalizes fill answers and checks order answers exactly', () => {
    expect(isCorrect({ ...base, type: 'fill', answer: 'forward_once' } as QuizItem, ' Forward_Once。')).toBe(true)
    expect(isCorrect({ ...base, type: 'order', answer: ['a', 'b'] } as QuizItem, 'b|a')).toBe(false)
    expect(isCorrect({ ...base, type: 'short', answer: 'x' } as QuizItem, 'x')).toBeNull()
    expect(isCorrect({ ...base, type: 'choice', answer: 'A' } as QuizItem, undefined)).toBeNull()
  })
})

describe('code quiz rendering', () => {
  it('allows local grading before mastery is available without writing an unverifiable mastery row', async () => {
    const quiz: QuizItem[] = [{
      id: 'q1', type: 'choice', question: '范围', concept: '输入', code: null, code_ref: null,
      options: ['范围甲', '范围乙'], answer: '范围甲', explanation: '', refs: [],
    }]
    const note = { id: 'n1', notebook_id: 'nb-1', meta: { quiz } } as unknown as Parameters<typeof QuizView>[0]['note']
    const request = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/mastery') && !init?.method) return new Promise<Response>(() => {})
      return new Response(JSON.stringify(init?.method ? note : [note]), { headers: { 'Content-Type': 'application/json' } })
    })
    vi.stubGlobal('fetch', request)
    try {
      render(<QueryClientProvider client={new QueryClient()}><QuizView note={note} chunks={chunks} onOpenRef={vi.fn()} /></QueryClientProvider>)
      await userEvent.click(screen.getByText('范围甲'))
      expect(screen.getByText(/答对了/)).toBeVisible()
      expect(screen.getByText('部分作答仅有本地反馈')).toBeVisible()
      expect(request.mock.calls.filter(([, init]) => init?.method).map(([, init]) => init?.method)).toEqual(['PATCH'])
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('keeps answering locally after an unmatched progress read without replaying the write', async () => {
    const quiz = ['q1', 'q2'].map((id): QuizItem => ({
      id, type: 'choice', question: id, code: null, code_ref: null, options: [`${id}甲`, `${id}乙`],
      answer: `${id}甲`, explanation: '', refs: [],
    }))
    const note = { id: 'n1', notebook_id: 'nb-1', meta: { quiz } } as unknown as Parameters<typeof QuizView>[0]['note']
    const request = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method) throw new TypeError('offline')
      return new Response(JSON.stringify([note]), { headers: { 'Content-Type': 'application/json' } })
    })
    vi.stubGlobal('fetch', request)
    try {
      render(<QueryClientProvider client={new QueryClient()}><QuizView note={note} chunks={chunks} onOpenRef={vi.fn()} /></QueryClientProvider>)
      await userEvent.click(screen.getByText('q1甲'))
      await userEvent.click(await screen.findByRole('button', { name: '核对答题进度' }))
      await userEvent.click(await screen.findByRole('button', { name: '保留本地答案并继续' }))
      await userEvent.click(screen.getByText('q2甲'))
      expect(screen.getAllByText(/答对了/)).toHaveLength(2)
      expect(request.mock.calls.filter(([, init]) => init?.method)).toHaveLength(1)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('retains the local result and reports both rejected persistence requests', async () => {
    const request = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => init?.method
      ? new Response('{}', { status: 503 })
      : new Response('[]', { headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', request)
    try {
      const quiz: QuizItem[] = [{
        id: 'q1', type: 'choice', question: '选择范围', concept: '输入范围', code: null, code_ref: null,
        options: ['范围甲'.repeat(32), '范围乙'], answer: '范围甲'.repeat(32), explanation: '', refs: [],
      }]
      const note = { id: 'n1', notebook_id: 'nb-1', meta: { quiz } } as unknown as Parameters<typeof QuizView>[0]['note']
      render(
        <QueryClientProvider client={new QueryClient()}>
          <QuizView note={note} chunks={chunks} onOpenRef={vi.fn()} />
        </QueryClientProvider>,
      )
      await userEvent.click(screen.getByText('范围甲'.repeat(32)))
      expect(await screen.findByText('答题进度未保存')).toBeInTheDocument()
      expect(await screen.findByText('掌握记录未保存')).toBeInTheDocument()
      expect(screen.getByText(/答对了/)).toBeInTheDocument()
      expect(request.mock.calls.filter(([, init]) => init?.method)).toHaveLength(2)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('renders backticked identifiers as code, not literal backticks', () => {
    const quiz: QuizItem[] = [{
      id: 'q1', type: 'choice', question: '关于 `DetectMultiBackend.forward`，哪项正确？', code: null, code_ref: null,
      options: ['按 `self.pt` 分支', '<b>x</b>'], answer: '按 `self.pt` 分支', explanation: '', refs: [],
    }]
    const note = { id: 'n1', notebook_id: 'nb-1', meta: { quiz } } as unknown as Parameters<typeof QuizView>[0]['note']
    render(
      <QueryClientProvider client={new QueryClient()}>
        <QuizView note={note} chunks={chunks} onOpenRef={() => {}} />
      </QueryClientProvider>,
    )
    expect(screen.getByText('DetectMultiBackend.forward').tagName).toBe('CODE')
    expect(screen.queryByText(/`/)).toBeNull()
    expect(screen.getByText('<b>x</b>')).toBeInTheDocument()
  })
})

describe('notebook chat timeline', () => {
  function renderTimeline(props: Partial<Parameters<typeof MessageTimeline>[0]> = {}) {
    const client = new QueryClient()
    return render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <MessageTimeline messages={[]} {...props} />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('flags long uncited answers but not clarifying questions', () => {
    const long = '这是一个很长的事实性回答。'.repeat(20)
    const ask = `${'它下面有好几项研究，标题几乎一样。'.repeat(10)}\n\n请告诉我要审阅哪一份；我会再直接改写。`
    renderTimeline({ messages: [message('a1', 1, 'assistant', long), message('a2', 2, 'assistant', ask)] })
    expect(screen.getAllByText('未附引用')).toHaveLength(1)
  })

  it('shows a recorded lens and does not invent one for an old message', () => {
    renderTimeline({
      messages: [
        message('u1', 1, 'user', '讲一下队列', { preference_snapshot: { schema_version: 1, lens: 'implementation' } }),
        message('u2', 2, 'user', '旧问题'),
      ],
    })
    expect(screen.getByText('本次使用：实现细节')).toBeInTheDocument()
    expect(screen.getAllByText(/本次使用/)).toHaveLength(1)
  })

  it('shows the notebook guide when there are no messages', () => {
    renderTimeline({ emptyState: <p>添加一个仓库开始学习</p> })
    expect(screen.getByText('添加一个仓库开始学习')).toBeInTheDocument()
  })

  it('saves an answer as a note and masks task ids in user text', async () => {
    const onSaveNote = vi.fn()
    renderTimeline({
      messages: [
        message('u1', 1, 'user', `审阅 ${TASK}`),
        message('a1', 2, 'assistant', '结论 [S1.2]。'),
      ],
      onSaveNote,
      formatUserText: (text) => maskTaskIds(text, { [TASK]: 'YOLOv5' }),
    })
    expect(screen.getByText('审阅 「YOLOv5」')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(TASK)
    await userEvent.click(screen.getByRole('button', { name: /存为笔记/ }))
    expect(onSaveNote).toHaveBeenCalledWith(expect.objectContaining({ id: 'a1' }))
  })

  it('lets the user pick a task by name when several match', async () => {
    const onChooseTask = vi.fn()
    const choice = (id: string, title: string) => ({ kind: 'task' as const, task_id: id, title, status: 'COMPLETED', updated_at: null, has_report: true })
    renderTimeline({
      messages: [message('t1', 1, 'tool', '', { tool_call_id: 'call-1' })],
      toolCardsById: {
        'call-1': {
          id: 'call-1', label: '查找研究任务', status: 'completed', summary: '找到 2 个任务', nextAction: null,
          taskId: null, evidenceIds: [], technicalMetadata: {}, toolName: 'research_read.find_tasks',
          choices: [choice('a'.repeat(32), 'YOLOv5 检测'), choice('b'.repeat(32), 'YOLOv5 训练')],
        },
      },
      onChooseTask,
    })
    expect(screen.getByLabelText('选择研究任务')).toHaveTextContent('找到 2 个可能的研究任务')
    expect(document.body).not.toHaveTextContent('a'.repeat(32))
    await userEvent.click(screen.getByRole('button', { name: /YOLOv5 训练/ }))
    expect(onChooseTask).toHaveBeenCalledWith(expect.objectContaining({ task_id: 'b'.repeat(32) }))
  })
})

describe('notebook answer redaction', () => {
  it('keeps arithmetic like /255 and hides only lines that leak paths or secrets', async () => {
    const { redactAgentMarkdown } = await import('@/features/agent/toolPresentation')
    expect(redactAgentMarkdown('归一化（`/255`）后前向 [S1.2]', 'x')).toBe('归一化（`/255`）后前向 [S1.2]')
    const out = redactAgentMarkdown('第一行正常\n读取 /workspace/MO-p5/runtime/mo.db\napi_key=sk-abcdefghijk', 'x')
    expect(out).toContain('第一行正常')
    expect(out).not.toContain('/workspace')
    expect(out).not.toContain('sk-abcdefghijk')
    expect(redactAgentMarkdown('/etc/passwd', 'fallback')).toBe('fallback')
  })
})

describe('workspace learning ownership', () => {
  afterEach(() => { vi.unstubAllGlobals(); glossaryReviewRequest.noteId = null })
  const quiz: QuizItem[] = ['q1', 'q2'].map(id => ({ id, type: 'choice', question: id, concept: 'same', code: null, code_ref: null, options: [`${id}甲`, `${id}乙`], answer: `${id}甲`, explanation: '', refs: [] }))
  const makeNote = (id: string, kind: 'quiz' | 'glossary', notebook_id = 'nb-1'): NotebookNote => ({
    id, notebook_id, title: id, content: '', kind, origin: 'studio', status: 'ready', source_message_id: null, evidence_ids: [], created_at: '', updated_at: '',
    meta: kind === 'quiz' ? { quiz } : { glossary: [{ id: 'g1', term: 'same', explanation: '解释', location: '', refs: [] }, { id: 'g2', term: 'other', explanation: '另一个', location: '', refs: [] }] },
  }) as NotebookNote
  function setup(initial = 'quiz') {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    function Workspace({ id, changed = false }: { id: string; changed?: boolean }) {
      const [open, setOpen] = useState<string | null>(initial)
      const notes = [makeNote('quiz', 'quiz', id), makeNote('glossary', 'glossary', id)]
      if (changed) notes[0] = { ...notes[0], meta: { quiz: [{ ...quiz[0], question: 'replacement', answer: 'q1乙' }] } }
      const generation = useStudioGeneration(id, notes, 1, false, true)
      return <StudioPanel notebookId={id} notes={notes} generation={generation} enabledSources={1} chunks={chunks}
        onAsk={vi.fn()} onOpenRef={vi.fn()} onEvidence={vi.fn()} onResearch={vi.fn()} onOpenSettings={vi.fn()}
        openNoteId={open} setOpenNoteId={setOpen} />
    }
    const element = (id = 'nb-1', changed = false) => <QueryClientProvider client={client}><Workspace id={id} changed={changed} /></QueryClientProvider>
    const view = render(element())
    return { client, change: (id: string, changed = false) => view.rerender(element(id, changed)) }
  }
  async function reopen(name: string) {
    fireEvent.click(screen.getByRole('button', { name: '返回 Studio' }))
    expect(screen.queryByRole('radio')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: new RegExp(`^${name}`) }))
  }
  it('honors a new guided review request when reopening a retained glossary', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify([
      { concept_key: 'same', status: 'mastered' }, { concept_key: 'other', status: 'review' },
    ]))))
    setup('glossary')
    await waitFor(() => expect(screen.getByRole('button', { name: '记住了' })).toHaveAttribute('aria-pressed', 'true'))
    fireEvent.click(screen.getByRole('radio', { name: '列表' }))
    fireEvent.click(screen.getByRole('button', { name: '返回 Studio' }))
    glossaryReviewRequest.noteId = 'glossary'
    fireEvent.click(screen.getByRole('button', { name: /^glossary/ }))
    expect(await screen.findByText('复习模式')).toBeVisible()
    expect(screen.getByTestId('flashcard')).toHaveTextContent('other')
  })
  it('starts a fresh guided review at the first weak card front without writing mastery', async () => {
    const request = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method) return new Response('{}')
      return new Response(JSON.stringify([
        { concept_key: 'same', status: 'mastered' }, { concept_key: 'other', status: 'review' },
      ]))
    })
    vi.stubGlobal('fetch', request)
    setup('glossary')
    await waitFor(() => expect(screen.getByRole('button', { name: '记住了' })).toHaveAttribute('aria-pressed', 'true'))
    fireEvent.click(screen.getByRole('button', { name: '下一张' }))
    fireEvent.click(screen.getByRole('button', { name: '翻面看解释' }))
    expect(screen.getByRole('button', { name: '返回卡片正面' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '返回 Studio' }))
    glossaryReviewRequest.noteId = 'glossary'
    fireEvent.click(screen.getByRole('button', { name: /^glossary/ }))

    expect(await screen.findByText('复习模式')).toBeVisible()
    expect(screen.getByTestId('flashcard')).toHaveTextContent('other')
    expect(screen.getByRole('button', { name: '翻面看解释' })).toBeVisible()
    expect(screen.queryByText('这一轮看完了')).toBeNull()
    expect(request.mock.calls.filter(([, init]) => init?.method)).toHaveLength(0)
  })
  it('finishes a hidden glossary write without stealing focus or starting another read', async () => {
    let finish: (response: Response) => void = () => {}
    const request = vi.fn((_input: RequestInfo | URL, init?: RequestInit): Promise<Response> => init?.method
      ? new Promise(resolve => { finish = resolve }) : Promise.resolve(new Response('[]')))
    vi.stubGlobal('fetch', request)
    setup('glossary')
    await waitFor(() => expect(screen.getByRole('button', { name: '记住了' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: '记住了' }))
    await waitFor(() => expect(request.mock.calls.filter(([, init]) => init?.method)).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: '返回 Studio' }))
    const visibleControl = screen.getByRole('button', { name: '生成学习指南' })
    visibleControl.focus()
    const reads = request.mock.calls.length
    await act(async () => finish(new Response(JSON.stringify({ concept_key: 'same', status: 'mastered', attempts: 1 }))))
    expect(visibleControl).toHaveFocus()
    expect(screen.queryByRole('button', { name: '记住了' })).toBeNull()
    expect(request).toHaveBeenCalledTimes(reads)
  })
  it('keeps pending quiz ownership and local-only recovery through Studio and another note', async () => {
    const failures: ((reason: Error) => void)[] = []
    const request = vi.fn((input: RequestInfo | URL, init?: RequestInit): Promise<Response> => init?.method
      ? new Promise((_resolve, reject) => failures.push(reject))
      : Promise.resolve(new Response(JSON.stringify(String(input).endsWith('/notes') ? [makeNote('quiz', 'quiz')] : []))))
    vi.stubGlobal('fetch', request)
    const view = setup()
    await waitFor(() => expect(view.client.getQueryData(notebookKeys.mastery('nb-1'))).toEqual([]))
    fireEvent.click(screen.getByRole('radio', { name: 'q1甲' }))
    await waitFor(() => expect(failures).toHaveLength(2))
    await reopen('quiz')
    expect(screen.getByRole('radio', { name: 'q2甲' })).toHaveAttribute('aria-disabled', 'true')
    await act(async () => failures.forEach(reject => reject(new TypeError('lost'))))
    fireEvent.click(await screen.findByRole('button', { name: '核对答题进度' }))
    fireEvent.click(await screen.findByRole('button', { name: '保留本地答案并继续' }))
    fireEvent.click(screen.getByRole('button', { name: '核对掌握记录' }))
    fireEvent.click(await screen.findByRole('button', { name: '按已读状态继续' }))
    await reopen('glossary')
    await reopen('quiz')
    expect(screen.getByText(/答对了/)).toBeVisible()
    expect(screen.getByText('前一次答题进度仍无法确认')).toBeVisible()
    fireEvent.click(screen.getByRole('radio', { name: 'q2甲' }))
    expect(screen.getAllByText(/答对了/)).toHaveLength(2)
    expect(request.mock.calls.filter(([, init]) => init?.method)).toHaveLength(2)
  })
  it('keeps pending and unknown glossary concepts protected while unrelated concepts remain usable', async () => {
    let fail: (reason: Error) => void = () => {}
    const request = vi.fn((_input: RequestInfo | URL, init?: RequestInit): Promise<Response> => init?.method
      ? new Promise((_resolve, reject) => { fail = reject }) : Promise.resolve(new Response('[]')))
    vi.stubGlobal('fetch', request)
    setup('glossary')
    await waitFor(() => expect(screen.getByRole('button', { name: '记住了' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: '记住了' }))
    await waitFor(() => expect(request.mock.calls.filter(([, init]) => init?.method)).toHaveLength(1))
    await reopen('glossary')
    expect(screen.getByRole('button', { name: '记住了' })).toBeDisabled()
    await act(async () => fail(new TypeError('lost')))
    fireEvent.click(await screen.findByRole('button', { name: '核对掌握记录' }))
    fireEvent.click(await screen.findByRole('button', { name: '按已读状态继续' }))
    await reopen('quiz')
    await reopen('glossary')
    expect(screen.getByRole('button', { name: '记住了' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '下一张' }))
    expect(screen.getByRole('button', { name: '记住了' })).toBeEnabled()
    expect(request.mock.calls.filter(([, init]) => init?.method)).toHaveLength(1)
  })
  it('isolates quiz answers from replacement content and another notebook without clearing uncertainty', async () => {
    const request = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method) throw new TypeError('lost')
      return new Response(JSON.stringify(String(input).endsWith('/notes') ? [makeNote('quiz', 'quiz')] : []))
    })
    vi.stubGlobal('fetch', request)
    const view = setup()
    await act(async () => {})
    fireEvent.click(screen.getByRole('radio', { name: 'q1甲' }))
    await screen.findByRole('button', { name: '核对答题进度' })
    view.change('nb-1', true)
    expect(screen.queryByText(/答对了|答错了/)).toBeNull()
    expect(screen.getByRole('radio', { name: 'q1甲' })).toHaveAttribute('aria-disabled', 'true')
    view.change('nb-2')
    expect(screen.queryByText('答题进度待核对')).toBeNull()
    expect(screen.getByRole('radio', { name: 'q1甲' })).toHaveAttribute('aria-checked', 'false')
  })
})
