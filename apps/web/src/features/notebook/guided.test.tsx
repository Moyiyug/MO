import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { GuidedSession, GuidedState } from '@/types/notebook'

import { notebookKeys } from '@/api/notebooks'
import { MessageTimeline } from '@/features/agent/components/MessageTimeline'
import { useAgentUiStore } from '@/stores/agentUiStore'

import { NotebookLayout } from './NotebookLayout'
import { GuidedLearningView } from './GuidedLearningView'
import { GUIDED_LENS_NOTE } from './settingsWrite'
import type { ChunkIndex } from './useChunkIndex'

const chunks: ChunkIndex = { byRef: {}, titleByPrefix: { S1: 'nmslib/hnswlib' }, sourceIdByPrefix: { S1: 's1' } }

const step = (index: number, status: GuidedSession['steps'][number]['status']) => ({
  index, concept: `concept${index}`, title: `第${index + 1}步标题`, objective: '目标', anchors: ['S1.2'], status, mastery: null,
})

const checking: GuidedSession = {
  id: 'gs1', status: 'active', goal: '读懂 HNSW 插入', level: 'mainline', level_label: '读懂主流程：顺着调用链', phase: 'checking', busy: null, error: null,
  current_step: 1,
  steps: [step(0, 'mastered'), step(1, 'current'), step(2, 'pending')],
  lesson: {
    concept: '`addPoint`', conclusion: '`addPoint` 先选层再连边 [S1.2]', points: ['随机层号 [S1.2]', '自顶向下贪心 [S1.2]'],
    code: { ref: 'S1.2', path: 'hnswlib/hnswalg.h', start_line: 120, end_line: 121, text: 'int level = getRandomLevel(mult_);\nif (level > maxlevel_) {' },
    code_note: '第 120 行决定层号', details: '更多细节 [S1.2]', refs: ['S1.2'],
  },
  check: { question: '新点的层号由什么决定？', kind: 'short', options: [], code: null, code_ref: null, refs: ['S1.2'] },
  attempts: 1, hint_level: 1,
  hints: [{ t: 2, level: 1, text: '想想 mult_ 的作用', refs: [] }],
  feedback: [{ t: 1, answer: '随便', verdict: 'incorrect', score: 0.1, text: '没说到随机层', missing: ['getRandomLevel'] }],
  asides: [{ t: 3, question: 'ef 是啥', answer: '查询候选表大小 [S1.2]', refs: ['S1.2'] }],
  remediation: null, summary: null, updated_at: '2026-10-20T00:00:00Z',
}

let state: GuidedState = { session: checking, weak_concepts: [], suggested_goal: '读懂主流程' }
async function guidedFetch(input: RequestInfo | URL, init?: RequestInit) {
  const path = String(input)
  const payload = path.endsWith('/settings') ? { guided: true, lens: 'balanced', revision: 1 }
    : /\/guided(?:\/|$)/.test(path) ? state
      : []
  return new Response(JSON.stringify(payload), { status: init?.method === 'POST' ? 202 : 200, headers: { 'Content-Type': 'application/json' } })
}
const fetchMock = vi.fn(guidedFetch)

const renderView = (props: Partial<Parameters<typeof GuidedLearningView>[0]> = {}) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <GuidedLearningView notebookId="nb-1" chunks={chunks} enabledSources={1} onOpenRef={vi.fn()} onExit={vi.fn()} onReviewCards={vi.fn()} onWeakQuiz={vi.fn()} {...props} />
    </QueryClientProvider>,
  )

const posted = () =>
  fetchMock.mock.calls
    .filter(([, init]) => (init as RequestInit | undefined)?.method === 'POST')
    .map(([url, init]) => [String(url), JSON.parse(String((init as RequestInit).body))] as const)

describe('guided learning view', () => {
  function workspace() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const element = (id: string) => <MemoryRouter><QueryClientProvider client={client}>
      <NotebookLayout conversationId={id}
        conversation={{ id, kind: 'notebook', title: '笔记本', status: 'idle', last_message_seq: 0, last_event_seq: 0, active_turn_id: null, created_at: '', updated_at: '', archived_at: null }}
        messages={[]} streamConnection="offline" archived={false} activeTurn={false} evidenceTaskIds={{}}
        onEvidence={vi.fn()} composer={() => null} timeline={() => null} />
    </QueryClientProvider></MemoryRouter>
    const view = render(element('nb-1'))
    return {
      client,
      mode: async (guided: boolean) => {
        act(() => { client.setQueryData(notebookKeys.settings('nb-1'), { guided, lens: 'balanced', revision: 2 }) })
        await waitFor(() => expect(Boolean(screen.queryByRole('region', { name: '引导学习' }))).toBe(guided))
      },
      notebook: (id: string) => view.rerender(element(id)),
      session: (session: GuidedSession) => act(() => { state = { ...state, session }; client.setQueryData(notebookKeys.guided('nb-1'), state) }),
    }
  }

  it('retains goal and level across modes but isolates another notebook', async () => {
    state = { session: null, weak_concepts: [], suggested_goal: '目标' }
    fetchMock.mockImplementation(guidedFetch)
    const view = workspace()
    fireEvent.change(await screen.findByRole('textbox', { name: '学习目标' }), { target: { value: '未发送的目标' } })
    fireEvent.click(screen.getByRole('radio', { name: /能改代码/ }))
    fireEvent.click(screen.getByRole('button', { name: /关注：/ }))
    expect(screen.getByRole('dialog', { name: '选择关注视角' })).toBeVisible()
    await view.mode(false)
    expect(screen.queryByRole('textbox', { name: '学习目标' })).toBeNull()
    expect(screen.queryByRole('dialog', { name: '选择关注视角' })).toBeNull()
    await view.mode(true)
    expect(await screen.findByRole('textbox', { name: '学习目标' })).toHaveValue('未发送的目标')
    expect(screen.getByRole('radio', { name: /能改代码/ })).toBeChecked()
    view.notebook('nb-2')
    expect(await screen.findByRole('textbox', { name: '学习目标' })).toHaveValue('')
    expect(posted()).toHaveLength(0)
  })

  it('keeps the research learning draft between tabs and joins discussion after leaving guided mode', async () => {
    let guided = true
    const operations: string[] = []
    let completeModeSwitch: () => void = () => {}
    fetchMock.mockImplementation(async (input, init) => {
      const path = String(input)
      let payload: unknown
      if (path === '/api/proposals/research') {
        payload = { conversation_id: 'research', mode: 'discussion', stage: 'intake', seed: '验证窗口效果', contract: {}, task_proposals: [] }
      } else if (path === '/api/proposals/research/experiments') {
        payload = { experiments: [], examples: [], budget: { attempts: 0, max_attempts: 8, seconds: 0, max_seconds: 400 } }
      } else if (path === '/api/memory/research/research') {
        payload = { enabled: true, concepts: [], items: [], used: [] }
      } else if (path.endsWith('/settings')) {
        if (init?.method === 'PATCH') {
          operations.push('switch mode')
          await new Promise<void>(resolve => { completeModeSwitch = resolve })
          guided = false
        }
        payload = { guided, lens: 'balanced', revision: guided ? 1 : 2 }
      } else if (path.endsWith('/messages') && init?.method === 'POST') {
        operations.push(JSON.parse(String(init.body)).content)
        payload = {}
      } else return guidedFetch(input, init)
      return new Response(JSON.stringify(payload), { status: init?.method === 'POST' ? 202 : 200,
        headers: { 'Content-Type': 'application/json' } })
    })
    const snapshot = { schema_version: 1, lens: 'balanced' } as const
    const messages = [{ id: 'research-message', conversation_id: 'research', seq: 1, role: 'user' as const,
      content: '怎么验证窗口长度？', turn_id: 'research-turn', tool_call_id: null, task_id: null, evidence_ids: [],
      idempotency_key: null, input_fingerprint: null, created_at: '', preference_snapshot: snapshot }]
    render(<MemoryRouter><QueryClientProvider client={new QueryClient()}>
      <NotebookLayout conversationId="research"
        conversation={{ id: 'research', kind: 'proposal', title: '验证窗口效果', status: 'idle', last_message_seq: 1,
          last_event_seq: 0, active_turn_id: null, created_at: '', updated_at: '', archived_at: null,
          active_turn_preference_snapshot: snapshot }}
        messages={messages} streamConnection="offline" archived={false} activeTurn={false} evidenceTaskIds={{}}
        onEvidence={vi.fn()} composer={() => null} timeline={props => <MessageTimeline {...props} messages={messages} />} />
    </QueryClientProvider></MemoryRouter>)
    const panels = within(screen.getByRole('group', { name: '工作区面板' }))
    fireEvent.click(await panels.findByRole('button', { name: '研究' }))
    const tabs = within(await screen.findByRole('navigation', { name: '研究内容' }))
    fireEvent.click(tabs.getByRole('button', { name: '学习' }))
    const topic = screen.getByRole('textbox', { name: '想讨论的概念或问题' })
    fireEvent.change(topic, { target: { value: '窗口长度' } })
    fireEvent.click(tabs.getByRole('button', { name: '实验' }))
    fireEvent.click(tabs.getByRole('button', { name: '学习' }))
    expect(screen.getByRole('textbox', { name: '想讨论的概念或问题' })).toHaveValue('窗口长度')
    expect(screen.queryByText('内置方法说明')).not.toBeInTheDocument()
    const memory = within(screen.getByRole('region', { name: '项目记忆' }))
    fireEvent.click(await memory.findByRole('button', { name: '添加偏好' }))
    expect(memory.getByRole('textbox', { name: '希望怎样解释？' })).toBeVisible()
    fireEvent.click(memory.getByRole('button', { name: '取消' }))

    fireEvent.click(screen.getByRole('button', { name: /帮我理解/ }))
    await waitFor(() => expect(operations).toEqual(['switch mode']))
    await act(async () => completeModeSwitch())
    await waitFor(() => expect(operations).toEqual(['switch mode', expect.stringContaining('「窗口长度」')]))
    expect(await screen.findByRole('heading', { name: '研究讨论' })).toBeVisible()
    expect(screen.getByText('怎么验证窗口长度？')).toBeVisible()
    expect(screen.queryByRole('button', { name: /关注：/ })).not.toBeInTheDocument()
    expect(screen.queryAllByText('本次使用：均衡')).toHaveLength(0)

    await userEvent.click(screen.getByRole('button', { name: '对话设置' }))
    await userEvent.click(screen.getByRole('menuitem', { name: '学习目标与对话设置' }))
    const settings = within(await screen.findByRole('dialog', { name: '学习目标与对话设置' }))
    expect(settings.getByRole('textbox', { name: '我想搞懂什么' })).toBeVisible()
    expect(settings.getByText('学习水平与回复偏好')).toBeVisible()
    expect(settings.queryAllByText(/关注视角/)).toHaveLength(0)
  })

  it('restores the last research tab and experiment when returning to a proposal', async () => {
    const scrollIntoView = vi.fn()
    const originalScroll = HTMLElement.prototype.scrollIntoView
    HTMLElement.prototype.scrollIntoView = scrollIntoView
    const study = { id: 'fixed-window', status: 'draft', revision: 1, versions: [{
      revision: 1, spec: { domain: 'bandit', title: '窗口练习', question: '窗口有帮助吗？', settings: {} },
      review: { blockers: [], settings: {}, settings_labels: {}, methods: {}, conditions: {} },
      research_version: 1, differences: {}, runs: [],
    }] }
    fetchMock.mockImplementation(async (input, init) => {
      const path = String(input)
      let payload: unknown
      if (path.endsWith('/experiments')) {
        payload = { experiments: [study], examples: [], budget: { attempts: 0, max_attempts: 8, seconds: 0, max_seconds: 400 } }
      } else if (path.startsWith('/api/proposals/')) {
        payload = { conversation_id: path.split('/').at(-1), mode: 'discussion', stage: 'intake', seed: '验证窗口效果', contract: {}, task_proposals: [] }
      } else if (path.endsWith('/settings')) {
        payload = { guided: false, lens: 'balanced', revision: 1 }
      } else return guidedFetch(input, init)
      return new Response(JSON.stringify(payload), { headers: { 'Content-Type': 'application/json' } })
    })

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const element = (id: string) => <MemoryRouter><QueryClientProvider client={client}>
      <NotebookLayout conversationId={id}
        conversation={{ id, kind: 'proposal', title: '验证窗口效果', status: 'idle', last_message_seq: 0,
          last_event_seq: 0, active_turn_id: null, created_at: '', updated_at: '', archived_at: null }}
        messages={[]} streamConnection="offline" archived={false} activeTurn={false} evidenceTaskIds={{}}
        onEvidence={vi.fn()} composer={() => null} timeline={() => null} />
    </QueryClientProvider></MemoryRouter>
    const openSide = async () => {
      const panels = within(screen.getByRole('group', { name: '工作区面板' }))
      fireEvent.click(await panels.findByRole('button', { name: '研究' }))
      return within(await screen.findByRole('navigation', { name: '研究内容' }))
    }
    const view = render(element('research-return'))
    try {
      const tabs = await openSide()
      fireEvent.click(tabs.getByRole('button', { name: '实验' }))
      fireEvent.click(await screen.findByRole('button', { name: '查看方案：窗口练习' }))
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalledTimes(1))

      view.rerender(element('another-proposal'))
      expect((await openSide()).getByRole('button', { name: '摘要' })).toHaveAttribute('aria-pressed', 'true')
      view.rerender(element('research-return'))
      await waitFor(() => expect(scrollIntoView).toHaveBeenCalledTimes(2))
      expect((await openSide()).getByRole('button', { name: '实验' })).toHaveAttribute('aria-pressed', 'true')
    } finally {
      HTMLElement.prototype.scrollIntoView = originalScroll
    }
  })

  it('retains pending and unknown answers across modes without unlocking replay', async () => {
    let reject: (error: Error) => void = () => {}
    fetchMock.mockImplementation((input, init) => init?.method === 'POST'
      ? new Promise((_resolve, fail) => { reject = fail }) : guidedFetch(input, init))
    const view = workspace()
    const answer = () => screen.getByPlaceholderText('用一两句话回答；也可以问别的问题，或输入「直接告诉我」')
    await screen.findByRole('region', { name: '检查题' })
    fireEvent.change(answer(), { target: { value: '待核对答案' } })
    fireEvent.click(screen.getByRole('button', { name: '提交' }))
    await waitFor(() => expect(posted()).toHaveLength(1))
    await view.mode(false)
    await view.mode(true)
    expect(answer()).toHaveValue('待核对答案')
    expect(screen.getByRole('button', { name: '提交' })).toBeDisabled()
    await act(async () => reject(new TypeError('lost response')))
    await screen.findByRole('button', { name: '核对路线状态' })
    await view.mode(false)
    await view.mode(true)
    expect(screen.getByRole('button', { name: '提交' })).toBeDisabled()
    expect(answer()).toHaveValue('待核对答案')
    expect(posted()).toHaveLength(1)
  })

  it('does not apply an answer draft to a replacement question, step or session', async () => {
    fetchMock.mockImplementation(guidedFetch)
    const view = workspace()
    await screen.findByRole('region', { name: '检查题' })
    const answer = () => screen.getByPlaceholderText('用一两句话回答；也可以问别的问题，或输入「直接告诉我」')
    for (const next of [
      { ...checking, check: { ...checking.check!, question: '替换的问题' } },
      { ...checking, current_step: 2 },
      { ...checking, id: 'gs2' },
    ]) {
      fireEvent.change(answer(), { target: { value: '上一题草稿' } })
      view.session(next)
      await waitFor(() => expect(answer()).toHaveValue(''))
    }
  })

  beforeEach(() => vi.stubGlobal('fetch', fetchMock))
  afterEach(() => {
    useAgentUiStore.getState().closeSourcePreview()
    vi.unstubAllGlobals()
    fetchMock.mockReset()
    state = { session: checking, weak_concepts: [], suggested_goal: '读懂主流程' }
  })

  it('only returns to the reading origin for the preview opened by its citation', async () => {
    fetchMock.mockImplementation(async (input) => {
      const path = String(input)
      const sources = [
        { id: 's1', notebook_id: 'nb-1', ref: 'S1', kind: 'text', title: '引用来源', enabled: true, chunks: [{ id: 'chunk-1', ref: 'S1.2', text: '引文', meta: {} }] },
        { id: 's2', notebook_id: 'nb-1', ref: 'S2', kind: 'text', title: '直接打开的来源', enabled: true, chunks: [] },
      ]
      const payload = path.endsWith('/sources') ? sources
        : path.endsWith('/sources/s1') ? sources[0]
          : path.endsWith('/sources/s2') ? sources[1] : undefined
      if (!payload) return guidedFetch(input)
      return new Response(JSON.stringify(payload), { headers: { 'Content-Type': 'application/json' } })
    })
    render(
      <MemoryRouter>
        <QueryClientProvider client={new QueryClient()}>
          <NotebookLayout conversationId="nb-1"
            conversation={{ id: 'nb-1', kind: 'notebook', title: '笔记本', status: 'idle', last_message_seq: 0, last_event_seq: 0, active_turn_id: null, created_at: '', updated_at: '', archived_at: null }}
            messages={[]} streamConnection="offline" archived={false} activeTurn={false} evidenceTaskIds={{}}
            onEvidence={vi.fn()} composer={() => null} timeline={() => null}
          />
        </QueryClientProvider>
      </MemoryRouter>,
    )
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: '打开 S1.2' }))
    expect(screen.getByRole('button', { name: '返回引导学习' })).toBeVisible()

    const panels = within(screen.getByRole('group', { name: '工作区面板' }))
    await user.click(panels.getByRole('button', { name: '引导学习' }))
    await user.click(panels.getByRole('button', { name: '来源' }))
    expect(screen.getByRole('button', { name: '返回引导学习' })).toBeVisible()

    act(() => useAgentUiStore.getState().openSourcePreview({ notebookId: 'nb-1', sourceId: 's2' }))
    expect(await screen.findByRole('heading', { name: '直接打开的来源' })).toBeVisible()
    expect(screen.getByRole('button', { name: '返回来源列表' })).toBeVisible()
    expect(screen.queryByRole('button', { name: '返回引导学习' })).toBeNull()
  })

  it('shows the route, a real code excerpt and the check with feedback/hint/aside in order', async () => {
    const onOpenRef = vi.fn()
    renderView({ onOpenRef })
    const disclosure = await screen.findByText(/完整学习路线/)
    expect(disclosure.closest('details')).not.toHaveAttribute('open')
    expect(screen.getByRole('heading', { name: '第 2/3 步 · 第2步标题' })).toBeVisible()
    await userEvent.click(disclosure)
    const rail = await screen.findByRole('navigation', { name: '学习路线' })
    expect(within(rail).getByText('1/3')).toBeInTheDocument()
    expect(rail.querySelector('[aria-current="step"]')).toHaveTextContent('第2步标题')
    expect(screen.getByText('hnswlib/hnswalg.h:120-121')).toBeInTheDocument()
    expect(screen.getByText('121')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '打开 S1.2' }))
    expect(onOpenRef).toHaveBeenCalledWith('S1.2')
    const check = screen.getByRole('region', { name: '检查题' })
    const text = check.textContent ?? ''
    expect(text.indexOf('没说到随机层')).toBeLessThan(text.indexOf('想想 mult_'))
    expect(text.indexOf('想想 mult_')).toBeLessThan(text.indexOf('ef 是啥'))
    expect(within(check).getByRole('button', { name: /提示 2\/3/ })).toBeInTheDocument()
    expect(text).not.toContain('参考答案')
  })

  it('submits answers with Enter and routes skip / direct reveal as actions', async () => {
    renderView()
    const box = await screen.findByLabelText('你的回答')
    await userEvent.type(box, '由 getRandomLevel 随机决定{Enter}')
    await userEvent.click(screen.getByRole('button', { name: /我懂了，跳过/ }))
    await userEvent.click(screen.getByRole('button', { name: '直接告诉我' }))
    await waitFor(() => expect(posted()).toHaveLength(3))
    expect(posted().map(([, body]) => body.action)).toEqual(['answer', 'skip', 'reveal'])
    expect(posted()[0]).toEqual(['/api/notebooks/nb-1/guided/action', { action: 'answer', text: '由 getRandomLevel 随机决定' }])
  })

  it('keeps an answer after a rejected write and ignores IME Enter', async () => {
    fetchMock.mockImplementation(async (input, init) => init?.method === 'POST'
      ? new Response('{}', { status: 503 })
      : guidedFetch(input, init))
    renderView()
    const box = await screen.findByLabelText('你的回答')
    fireEvent.change(box, { target: { value: '选字并保留这段回答' } })
    fireEvent.keyDown(box, { key: 'Enter', keyCode: 229 })
    expect(posted()).toHaveLength(0)
    await userEvent.click(screen.getByRole('button', { name: '提交' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('提交失败')
    expect(box).toHaveValue('选字并保留这段回答')
    expect(screen.queryByRole('button', { name: '下一步' })).toBeNull()
  })

  it.each([
    ['给我一个提示', (session: GuidedSession): GuidedSession => ({
      ...session, hint_level: 2, hints: [...session.hints, { t: 4, level: 2, text: '另一个提示', refs: [] }],
    })],
    [`有  多重\t空白 ${'长'.repeat(620)}`, (session: GuidedSession): GuidedSession => ({
      ...session, feedback: [...session.feedback, { ...session.feedback[0], t: 4, answer: `有 多重 空白 ${'长'.repeat(620)}`.slice(0, 600) }],
    })],
  ] as const)('reconciles a lost response with the recorded result for %s', async (answer, apply) => {
    fetchMock.mockImplementation(async (input, init) => {
      if (init?.method !== 'POST') return guidedFetch(input, init)
      state = { ...state, session: apply(checking) }
      throw new TypeError('lost response')
    })
    renderView()
    const field = await screen.findByLabelText('你的回答')
    fireEvent.change(field, { target: { value: answer } })
    await userEvent.click(screen.getByRole('button', { name: '提交' }))
    await waitFor(() => expect(posted()).toHaveLength(1))
    await waitFor(() => expect(field).toHaveValue(''))
    expect(field).not.toHaveAttribute('readonly')
  })

  it.each([false, true])('can leave an unmatched check with input intact (active route: %s)', async (active) => {
    state = { ...state, session: active ? checking : null }
    fetchMock.mockImplementation(async (input, init) => {
      if (init?.method === 'POST') throw new TypeError('offline')
      return guidedFetch(input, init)
    })
    renderView()
    const field = await screen.findByLabelText(active ? '你的回答' : '学习目标')
    fireEvent.change(field, { target: { value: '稍后继续编辑' } })
    await userEvent.click(screen.getByRole('button', { name: active ? '提交' : '规划学习路线' }))
    expect(await screen.findByRole('button', { name: '核对路线状态' })).toBeEnabled()
    if (active) state = { ...state, session: { ...checking, updated_at: '2026-10-21', feedback: [...checking.feedback, { ...checking.feedback[0], answer: '其他回答' }] } }
    await userEvent.click(screen.getByRole('button', { name: '核对路线状态' }))
    await userEvent.click(await screen.findByRole('button', { name: '保留输入并继续' }))
    expect(field).toHaveValue('稍后继续编辑')
    expect(field).not.toHaveAttribute('readonly')
    expect(posted()).toHaveLength(1)
  })

  it.each(['same answer', 'edited answer', 'hint'] as const)('rechecks a delayed result before a new write (%s)', async (scenario) => {
    const hint = scenario === 'hint'
    const answer = '第一次提交的答案'
    const nextAnswer = scenario === 'edited answer' ? '新的答案' : answer
    fetchMock.mockImplementation(async (input, init) => {
      if (init?.method === 'POST' && posted().length === 1) throw new TypeError('lost response')
      return guidedFetch(input, init)
    })
    renderView()
    const field = await screen.findByLabelText('你的回答')
    const send = () => userEvent.click(screen.getByRole('button', { name: hint ? /提示 2\/3/ : '提交' }))
    if (!hint) fireEvent.change(field, { target: { value: answer } })
    await send()
    await userEvent.click(await screen.findByRole('button', { name: '核对路线状态' }))
    await userEvent.click(await screen.findByRole('button', { name: '保留输入并继续' }))
    state = { ...state, session: {
      ...checking, updated_at: '2026-10-21T00:00:00Z',
      ...(hint ? { hint_level: 2, hints: [...checking.hints, { t: 4, level: 2, text: '迟到的提示', refs: [] }] }
        : { feedback: [...checking.feedback, { ...checking.feedback[0], t: 4, answer, text: '原答案已判分' }] }),
    } }
    if (!hint) fireEvent.change(field, { target: { value: nextAnswer } })
    await send()
    await screen.findByText(hint ? '迟到的提示' : '原答案已判分')
    await waitFor(() => expect(field).not.toHaveAttribute('readonly'))
    expect(posted()).toHaveLength(scenario === 'edited answer' ? 2 : 1)
    if (scenario === 'edited answer') expect(posted()[1][1].text).toBe(nextAnswer)
  })

  it.each([false, true])('resolves an asynchronous grade failure with or without recorded feedback (%s)', async (recorded) => {
    const answer = '已发出的原答案'
    fetchMock.mockImplementation(async (input, init) => {
      if (init?.method !== 'POST') return guidedFetch(input, init)
      state = { ...state, session: {
        ...checking, updated_at: '2026-10-21T00:00:00Z', error: '批改失败，请再提交一次。',
        feedback: recorded ? [...checking.feedback, { ...checking.feedback[0], t: 4, answer, text: '原答案已记录' }] : checking.feedback,
      } }
      throw new TypeError('lost response')
    })
    renderView()
    const field = await screen.findByLabelText('你的回答')
    fireEvent.change(field, { target: { value: answer } })
    await userEvent.click(screen.getByRole('button', { name: '提交' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(recorded ? '后续' : '批改失败')
    await waitFor(() => expect(field).not.toHaveAttribute('readonly'))
    expect(screen.queryByRole('button', { name: '核对路线状态' })).toBeNull()
    expect(field).toHaveValue(recorded ? '' : answer)
    if (recorded) expect(screen.getByText('原答案已记录')).toBeVisible()
    expect(posted()).toHaveLength(1)
  })

  it.each([false, true])('keeps upstream error details out of guided feedback (active route: %s)', async (active) => {
    state = { ...state, session: active ? checking : null }
    fetchMock.mockImplementation(async (input, init) => init?.method === 'POST'
      ? new Response(JSON.stringify({ error: 'internal_error', detail: 'Traceback C:/private/secret.py sk-private-secret' }), { status: 503 })
      : guidedFetch(input, init))
    renderView()
    const field = await screen.findByLabelText(active ? '你的回答' : '学习目标')
    fireEvent.change(field, { target: { value: '暂时保留' } })
    await userEvent.click(screen.getByRole('button', { name: active ? '提交' : '规划学习路线' }))
    expect(await screen.findByRole('alert')).not.toHaveTextContent(/Traceback|private|secret/)
    expect(field).toHaveValue('暂时保留')
  })

  it('keeps a long goal available through a separate disclosure', async () => {
    const goal = '对照不同数据规模与搜索参数时的代码执行顺序和停止条件。'.repeat(8)
    state = { ...state, session: { ...checking, goal } }
    renderView()
    const disclosure = await screen.findByText('查看完整目标')
    expect(disclosure.closest('details')).not.toHaveAttribute('open')
    expect(screen.queryByText(goal, { exact: true })).toBeNull()
    expect(screen.getByRole('heading', { name: /第 2\/3 步/ })).toBeVisible()
    await userEvent.click(disclosure)
    expect(await screen.findByText(goal, { exact: true })).toBeVisible()
  })

  it('starts from the goal screen and lists weak concepts in the completion summary', async () => {
    state = { session: null, weak_concepts: [{ concept_key: 'ef_', term: '`ef_`', status: 'review' } as GuidedState['weak_concepts'][number]], suggested_goal: '读懂主流程' }
    const view = renderView()
    expect(await screen.findByText('ef_')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('radio', { name: /能改代码/ }))
    await userEvent.click(screen.getByRole('button', { name: /规划学习路线/ }))
    await waitFor(() => expect(posted()).toHaveLength(1))
    expect(posted()[0][1]).toEqual({ goal: '读懂主流程', level: 'modify' })
    view.unmount()

    const weak = { concept: '`addPoint`', title: '插入', anchors: ['S1.2'], attempts: 3, takeaway: null, misconceptions: ['以为层号固定'] }
    state = { ...state, session: { ...checking, phase: 'done', status: 'completed', summary: { mastered: [], weak: [weak], skipped: [], review_cards: 1, total: 3 } } }
    const onReviewCards = vi.fn()
    renderView({ onReviewCards })
    expect(await screen.findByText('易错：以为层号固定')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /用记忆卡片复习（再看看 1）/ }))
    expect(onReviewCards).toHaveBeenCalled()
  })

  it.each([/用记忆卡片复习/, /针对薄弱点出自测题/])('hands keyboard focus to Studio and restores it for %s', async (name) => {
    state = { ...state, session: { ...checking, phase: 'done', status: 'completed', summary: { mastered: [], weak: [], skipped: [], review_cards: 0, total: 3 } } }
    render(
      <MemoryRouter>
        <QueryClientProvider client={new QueryClient()}>
          <NotebookLayout conversationId="nb-1"
            conversation={{ id: 'nb-1', kind: 'notebook', title: '笔记本', status: 'idle', last_message_seq: 0, last_event_seq: 0, active_turn_id: null, created_at: '', updated_at: '', archived_at: null }}
            messages={[]} streamConnection="offline" archived={false} activeTurn={false} evidenceTaskIds={{}}
            onEvidence={vi.fn()} composer={() => null} timeline={() => null}
          />
        </QueryClientProvider>
      </MemoryRouter>,
    )
    const user = userEvent.setup()
    const trigger = await screen.findByRole('button', { name })
    trigger.focus()
    await user.keyboard('{Enter}')
    const panels = within(screen.getByRole('group', { name: '工作区面板' }))
    const studio = panels.getByRole('button', { name: 'Studio' })
    expect(studio).toHaveAttribute('aria-pressed', 'true')
    expect(studio).toHaveFocus()
    await user.click(panels.getByRole('button', { name: '引导学习' }))
    expect(trigger).toBeVisible()
    expect(trigger).toHaveFocus()
  })
  it('says the current route keeps its lens and will not plan a new one during an unknown save', async () => {
    const first = renderView()
    expect(await screen.findByText(GUIDED_LENS_NOTE)).toBeInTheDocument()
    expect(screen.getByText(/完整学习路线/)).toBeInTheDocument()
    first.unmount()

    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    client.setQueryData(notebookKeys.settingsWrite('nb-1'), {
      phase: 'unknown', pending: { lens: 'implementation' }, message: '保存结果待确认', baseRevision: 1,
    })
    state = { session: null, weak_concepts: [{ concept_key: 'ef_', term: '`ef_`', status: 'review' } as GuidedState['weak_concepts'][number]], suggested_goal: '读懂主流程' }
    render(
      <QueryClientProvider client={client}>
        <GuidedLearningView notebookId="nb-1" chunks={chunks} enabledSources={1} onOpenRef={vi.fn()} onExit={vi.fn()} onReviewCards={vi.fn()} onWeakQuiz={vi.fn()} />
      </QueryClientProvider>,
    )
    expect(await screen.findByText('ef_')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /规划学习路线/ })).toBeDisabled()
    expect(posted()).toHaveLength(0)
  })
})
