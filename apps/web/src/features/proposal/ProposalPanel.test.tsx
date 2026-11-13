import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { proposalKeys } from '@/api/proposals'
import type { ProposalView } from '@/types/proposal'

import {
  ProposalPanel,
  ProposalProgress,
  SCAN_LANDSCAPE_ASK,
  BUILD_MAP_ASK,
  DRAFT_CONTRACT_ASK,
  PROPOSE_DIRECTIONS_ASK,
  PROPOSE_TASKS_ASK,
} from './ProposalPanel'
import { resetStageKickoffsForTests } from './stageKickoffs'

vi.mock('@xyflow/react', () => ({
  ReactFlowProvider: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  ReactFlow: ({ nodes, onNodeClick }: { nodes: { id: string; data: { node: { label: string } } }[]; onNodeClick: (e: unknown, n: unknown) => void }) => (
    <div>{nodes.map((n) => <button key={n.id} type="button" onClick={() => onNodeClick({}, n)}>node-{n.data.node.label}</button>)}</div>
  ),
  Background: () => null, Controls: () => null, MiniMap: () => null, Handle: () => null,
  Position: { Left: 'left', Right: 'right' }, MarkerType: { ArrowClosed: 'arrowclosed' },
}))

const base = (over: Partial<ProposalView> = {}): ProposalView => ({
  id: 'p', conversation_id: 'c1', depth: 'fast', stage: 'intake', status: 'active', seed: 'RAG', round_count: 1,
  limits: { stage_rounds: 2, total_rounds: 8, per_round: 5, directions: [2, 3] },
  stages: (['intake', 'landscape', 'converge', 'vet', 'contract'] as const).map((id, i) => ({ id, label: ['起点', '全景', '收敛', '质询', '契约'][i], state: i === 0 ? 'active' : 'todo', rounds: 0 })),
  gate: { ok: false, reason: '还没记录研究动机' }, intake: {}, frontier: null, answered: [], scan: [], landscape: [], gaps: [],
  knowledge_map: { nodes: [] }, directions: [], chosen_direction: null,
  contract: { research_question: '', scope: [], inclusion_criteria: [], exclusion_criteria: [], success_criteria: [], assumptions: [], unknowns: [], must_cover: [] },
  contract_versions: [], task_proposals: [], stale: [], rounds: {}, ...over,
})

function renderPanel(view: ProposalView, onAsk = vi.fn()) {
  const qc = new QueryClient()
  render(
    <QueryClientProvider client={qc}><MemoryRouter>
      <ProposalProgress view={view} viewing={view.stage} busy={false} onAsk={onAsk} />
      <ProposalPanel view={view} viewing={view.stage} busy={false} onAsk={onAsk} />
    </MemoryRouter></QueryClientProvider>,
  )
  return onAsk
}

function renderChangingPanel(initial: ProposalView) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const onAsk = vi.fn()
  const element = (view: ProposalView, viewing = view.stage) => (
    <QueryClientProvider client={qc}><MemoryRouter>
      <ProposalProgress view={view} viewing={viewing} busy={false} onAsk={onAsk} />
      <ProposalPanel view={view} viewing={viewing} busy={false} onAsk={onAsk} />
    </MemoryRouter></QueryClientProvider>
  )
  const rendered = render(element(initial))
  return {
    onAsk,
    view: (view: ProposalView, viewing?: ProposalView['stage']) => rendered.rerender(element(view, viewing)),
    cache: () => qc.getQueryData<ProposalView>(proposalKeys.detail(initial.conversation_id)),
  }
}

afterEach(() => { vi.restoreAllMocks(); resetStageKickoffsForTests() })

describe('ProposalPanel', () => {
  it.each([false, true])('locks an unknown advance (force=%s) through failed and pending reads', async (force) => {
    const initial = base({ gate: { ok: !force, reason: '待补充' } })
    let finishRead: (response: Response) => void = () => {}
    const fetch = vi.spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(new TypeError('lost response'))
      .mockResolvedValueOnce(new Response('{}', { status: 503 }))
      .mockImplementationOnce(() => new Promise(resolve => { finishRead = resolve }))
    const panel = renderChangingPanel(initial)
    const advance = () => screen.getByRole('button', { name: force ? '跳过，继续' : '下一阶段' })
    fireEvent.click(advance())
    await screen.findByText('暂时无法确认操作结果。请先查看当前开题进度。')
    expect(advance()).toBeDisabled()
    fireEvent.click(advance())
    expect(fetch).toHaveBeenCalledTimes(1)
    panel.view({ ...initial, stage: 'landscape' }, 'intake')
    expect(screen.getByRole('button', { name: '回到这一步修改' })).toBeDisabled()
    panel.view({ ...initial, stage: 'landscape' })
    expect(panel.onAsk).not.toHaveBeenCalled()
    panel.view(initial)
    fireEvent.click(screen.getByRole('button', { name: '核对当前进度' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '核对当前进度' })).toBeEnabled())
    expect(advance()).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '核对当前进度' }))
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))
    expect(advance()).toBeDisabled()
    const next = base({ stage: 'landscape' })
    finishRead(new Response(JSON.stringify(next)))
    await waitFor(() => expect(panel.cache()).toEqual(next))
    panel.view(next)
    expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  })

  it('keeps all contract fields across earlier stage views and explicit conflict reload failures', async () => {
    const initial = base({ stage: 'contract', contract: { ...base().contract, research_question: '已保存' } })
    const current = { ...initial, contract: { ...initial.contract, research_question: '远端更新' } }
    const read = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('{}', { status: 503 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(current)))
    const panel = renderChangingPanel(initial)
    const question = () => screen.getByRole('textbox', { name: '研究问题' })
    fireEvent.change(question(), { target: { value: '本地草稿' } })
    panel.view(initial, 'intake')
    panel.view(initial, 'converge')
    expect(question()).toHaveValue('本地草稿')
    panel.view(current)
    expect(question()).toHaveValue('本地草稿')
    expect(screen.getByRole('button', { name: '保存契约' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '载入最新契约' }))
    expect(await screen.findByText('无法载入最新契约，草稿已保留。')).toBeInTheDocument()
    expect(question()).toHaveValue('本地草稿')
    fireEvent.click(screen.getByRole('button', { name: '载入最新契约' }))
    await waitFor(() => expect(question()).toHaveValue('远端更新'))
    expect(read.mock.calls.every(([, init]) => !init?.method || init.method === 'GET')).toBe(true)
  })

  it('retains newer typing when an earlier save is confirmed', async () => {
    const initial = base({ stage: 'contract', contract: { ...base().contract, research_question: '已保存', version: 1 } })
    const saved = { ...initial, contract: { ...initial.contract, research_question: '已提交' } }
    let confirm: (response: Response) => void = () => { throw new Error('save was not sent') }
    const write = vi.spyOn(globalThis, 'fetch').mockImplementation(() => new Promise(resolve => { confirm = resolve }))
    const panel = renderChangingPanel(initial)
    const question = screen.getByRole('textbox', { name: '研究问题' })
    fireEvent.change(question, { target: { value: '已提交' } })
    fireEvent.click(screen.getByRole('button', { name: '保存契约' }))
    fireEvent.change(question, { target: { value: '请求之后的编辑' } })
    await waitFor(() => expect(write).toHaveBeenCalledTimes(1))
    confirm(new Response(JSON.stringify(saved)))
    await waitFor(() => expect(panel.cache()).toEqual(saved))
    panel.view(saved)
    expect(question).toHaveValue('请求之后的编辑')
    expect(await screen.findByText(/仍有未保存/)).toBeInTheDocument()
  })

  it('keeps derivation selection on failure and guards a rapid duplicate click', async () => {
    const task = { id: 't1', title: '比较方法', goal: '评价数据', template: 'research_landscape', research_mode: 'paper_only' as const,
      repo_urls: [], paper_urls: [], task_id: null }
    const initial = base({ stage: 'contract', gate: { ok: false, reason: null, can_derive: true },
      contract: { ...base().contract, research_question: '对照问题' }, task_proposals: [task] })
    const derived = { ...initial, task_proposals: [{ ...task, task_id: 'new-task' }] }
    const write = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'private server detail' }), { status: 422 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(derived)))
    const panel = renderChangingPanel(initial)
    const check = screen.getByRole('checkbox', { name: /比较方法/ })
    fireEvent.click(check)
    fireEvent.click(screen.getByRole('button', { name: /创建 1 个任务/ }))
    expect(await screen.findByRole('alert')).not.toHaveTextContent('private server detail')
    expect(check).toBeChecked()
    const derive = screen.getByRole('button', { name: /创建 1 个任务/ })
    fireEvent.click(derive)
    fireEvent.click(derive)
    await waitFor(() => expect(panel.cache()).toEqual(derived))
    panel.view(derived)
    expect(screen.getByRole('link', { name: /比较方法/ })).toHaveAttribute('href', '/tasks/new-task/plan')
    expect(write.mock.calls).toHaveLength(2)
    expect(write.mock.calls.every(([url]) => String(url).endsWith('/derive'))).toBe(true)
  })

  it('scopes a passing check to the saved design and honors the stale review after saving text', async () => {
    const check = { schema_version: 1 as const, design_hash: 'a'.repeat(64), source_binding: 'b'.repeat(64),
      status: 'conditionally_consistent' as const, issues: [], checked_fields: ['objective'], unconfirmed_fields: [] }
    const initial = base({ stage: 'contract', gate: { ok: false, reason: null },
      contract: { ...base().contract, research_question: '原问题', version: 1 },
      experiment_design: { objective: '比较方法' }, experiment_review: check })
    const stale = { ...initial, contract: { ...initial.contract, research_question: '修改后的问题' },
      gate: { ok: false, reason: '请先核对影响实验方案的条件。', can_force: false, can_derive: false },
      experiment_review: { ...check, status: 'needs_information' as const, issues: [
        { code: 'DESIGN_REVIEW_STALE', field: 'experiment_design', severity: 'question' as const, message: '契约条件或引用来源已变化，请重新核对实验设计。' },
      ], checked_fields: [], unconfirmed_fields: ['experiment_design'] },
    }
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(stale)))
    const panel = renderChangingPanel(initial)
    fireEvent.change(screen.getByRole('textbox', { name: '研究问题' }), { target: { value: '修改后的问题' } })
    expect(screen.getByText(/未保存文字尚未核对/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '保存契约' }))
    await waitFor(() => expect(panel.cache()).toEqual(stale))
    panel.view(stale)
    expect(screen.getByText(/最近冻结版本 v1/)).toBeInTheDocument()
    expect(screen.getByText('还需确认')).toBeInTheDocument()
    expect(screen.queryByText('已核对已知条件')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '核对实验条件' })).toBeEnabled()
  })
  it('submits frontier answers; 不知道 sends an empty answer for the default', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(base()), { status: 200 }))
    renderPanel(base({ frontier: { stage: 'intake', round: 1, open: true, questions: [
      { id: 'i1-1', question: '关注哪类任务?', options: ['问答', '摘要'], recommended_answer: '问答', why: '最常见', kind: 'choice' },
      { id: 'i1-2', question: '时间?', options: [], recommended_answer: '3 个月', why: '', kind: 'text' },
    ] } }))
    fireEvent.click(screen.getByRole('radio', { name: '摘要' }))
    fireEvent.click(screen.getByRole('button', { name: /不知道，用推荐：3 个月/ }))
    fireEvent.click(screen.getByRole('button', { name: '提交回答' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toContain('/api/proposals/c1/answers')
    expect(JSON.parse(init.body as string).answers).toEqual([{ id: 'i1-1', answer: '摘要' }, { id: 'i1-2', answer: '不知道' }])
  })

  it('offers a forced skip when the gate is not met', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(base()), { status: 200 }))
    renderPanel(base())
    expect(screen.getByText('还没记录研究动机')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /跳过，继续/ }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string)).toEqual({ force: true })
  })

  it('shows the design conflict and disables advancing without an override', () => {
    const old = base()
    const onAsk = renderPanel(base({ stage: 'converge',
      contract: { ...old.contract, research_question: '检索准确性' },
      gate: { ok: false, reason: '实验设计有冲突', can_force: false },
      experiment_review: { schema_version: 1, design_hash: 'a'.repeat(64), source_binding: 'b'.repeat(64),
        status: 'blocked', issues: [{ code: 'SAMPLE_CAPACITY_EXCEEDED', field: 'planned_base_sizes',
          severity: 'block', message: '底库最多 1597 条。' }], checked_fields: [], unconfirmed_fields: [] },
    }))
    expect(screen.getByText('条件冲突')).toBeInTheDocument()
    expect(screen.getByText('底库最多 1597 条。')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下一阶段' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '核对实验条件' }))
    expect(onAsk).toHaveBeenCalledWith(expect.stringContaining('修订有冲突或待确认的条件'))
  })

  it('keeps a conflicting editable draft separate from the structured experiment conditions', () => {
    const old = base()
    const scope = '比较 2200 条底库和 1000 条底库两种容量方案'
    renderPanel(base({
      stage: 'converge',
      contract: { ...old.contract, version: 3, research_question: '检索对照', scope: [scope] },
      gate: { ok: false, reason: '需要确认数据范围', can_force: false },
      experiment_design: {
        objective: '检索对照', total_samples: 2460, held_out_samples: 310, disjoint_query_base: true,
        planned_base_sizes: [2150, 1000], evaluation_goal: 'same_corpus_accuracy',
        candidate_scope: '各档底库', truth_scope: '各档底库上的精确结果',
      },
      experiment_review: { schema_version: 1, design_hash: 'a'.repeat(64), source_binding: 'b'.repeat(64),
        status: 'needs_information', issues: [{ code: 'COMPARISON_SCOPE_UNKNOWN', field: 'truth_scope',
          severity: 'question', message: '请确认数据范围。' }], checked_fields: [], unconfirmed_fields: ['truth_scope'] },
    }))

    const declarations = within(screen.getByRole('region', { name: '结构化实验条件' }))
    expect(declarations.getByText('2460 条')).toBeInTheDocument()
    expect(declarations.getByText('310 条')).toBeInTheDocument()
    expect(declarations.getByText('2460 − 310 = 2150 条')).toBeInTheDocument()
    expect(declarations.getByText('2150、1000 条')).toBeInTheDocument()
    expect(declarations.getByText('各档底库上的精确结果')).toBeInTheDocument()
    expect(screen.getByText('请确认数据范围。')).toBeInTheDocument()
    const editableDraft = within(screen.getByRole('region', { name: '研究契约草稿' }))
    expect(editableDraft.getByDisplayValue(scope)).toBeInTheDocument()
    expect(editableDraft.getByText(/可能与上方结构化实验条件不同/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '下一阶段' })).toBeDisabled()
  })

  it('shows declared overlap and zero holdout without computing a disjoint capacity', () => {
    const old = base()
    renderPanel(base({
      stage: 'contract', contract: { ...old.contract, research_question: '覆盖实验' },
      experiment_design: { objective: '覆盖实验', total_samples: 1000, held_out_samples: 0,
        disjoint_query_base: false, planned_base_sizes: [250, 1000], evaluation_goal: 'corpus_coverage' },
    }))
    const declarations = within(screen.getByRole('region', { name: '结构化实验条件' }))
    expect(declarations.getByText('0 条')).toBeInTheDocument()
    expect(declarations.getByText('可重叠')).toBeInTheDocument()
    expect(declarations.getByText('候选覆盖')).toBeInTheDocument()
    expect(declarations.queryByText(/底库容量上限/)).not.toBeInTheDocument()
  })

  it('knowledge map: a wrong answer shows both answers and sends them to the Agent', async () => {
    const node = { id: 'n1', label: '向量索引', summary: '', prereqs: [], status: 'untested' as const, attempts: 0, last_answer: null,
      question: { stem: 'ANN 是?', options: ['近似最近邻', '人工神经网络'] } }
    const after = base({ stage: 'landscape', knowledge_map: { nodes: [{ ...node, status: 'gap', attempts: 1 }] },
      result: { node_id: 'n1', correct: false, status: 'gap', answer_index: 0, explain: 'ANN = approximate nearest neighbor', your_answer: '人工神经网络', correct_answer: '近似最近邻' } })
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(after), { status: 200 }))
    const onAsk = renderPanel(base({ stage: 'landscape', knowledge_map: { nodes: [node] } }))
    fireEvent.click(screen.getAllByRole('button', { name: /知识地图/ })[0])
    fireEvent.click(await screen.findByRole('radio', { name: /人工神经网络/ }))
    fireEvent.click(screen.getByRole('button', { name: '提交' }))
    expect(await screen.findByText(/你的答案：人工神经网络；正确答案：近似最近邻/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /让 Agent 讲解/ }))
    expect(onAsk).toHaveBeenCalledWith(expect.stringContaining('我的答案：人工神经网络'), { explain: true })
  })

  it('landscape empty state shows 扫描全景 and clicking it asks the agent', () => {
    const onAsk = renderPanel(base({ stage: 'landscape' }))
    const btn = screen.getByTestId('scan-landscape')
    expect(btn).toHaveTextContent('扫描全景')
    // auto-scan also fires once on mount
    expect(onAsk).toHaveBeenCalledWith(SCAN_LANDSCAPE_ASK)
    onAsk.mockClear()
    fireEvent.click(btn)
    expect(onAsk).toHaveBeenCalledWith(SCAN_LANDSCAPE_ASK)
  })

  it('does not re-scan when landscape already has items; auto-asks knowledge map instead', () => {
    const onAsk = renderPanel(base({
      stage: 'landscape',
      landscape: [{ id: 'L1', family: '检索', title: 'Dense retrieval', summary: '', refs: [], representative: [], label: null }],
      scan: [{ id: 'P1', kind: 'paper', title: 'DPR', url: null, year: 2020, summary: '' }],
    }))
    expect(screen.queryByTestId('scan-landscape')).not.toBeInTheDocument()
    expect(screen.getByTestId('build-knowledge-map')).toBeInTheDocument()
    expect(onAsk).toHaveBeenCalledWith(BUILD_MAP_ASK)
  })

  it('shows 质询风险 label not bare 可行性·低', () => {
    renderPanel(base({
      stage: 'vet',
      directions: [{
        id: 'D1', title: '方向甲', summary: '', research_question: 'Q', recommended: true,
        critiques: [{ id: 'D1-c1', kind: 'feasibility', severity: 'low', text: '能搭', evidence: [], resolution: null }],
      }],
    }))
    expect(screen.getByText(/可行性 · 质询风险 · 低/)).toBeInTheDocument()
    expect(screen.queryByText(/^可行性 · 低$/)).not.toBeInTheDocument()
  })

  it('converge empty contract shows 起草研究契约 and auto-asks once', () => {
    const onAsk = renderPanel(base({ stage: 'converge', gate: { ok: false, reason: '研究问题草案还没写进契约' } }))
    expect(screen.getByTestId('draft-contract')).toHaveTextContent('起草研究契约')
    expect(onAsk).toHaveBeenCalledWith(DRAFT_CONTRACT_ASK)
    expect(screen.queryByRole('region', { name: '结构化实验条件' })).not.toBeInTheDocument()
    expect(screen.getByRole('region', { name: '研究契约' })).toBeInTheDocument()
    onAsk.mockClear()
    fireEvent.click(screen.getByTestId('draft-contract'))
    expect(onAsk).toHaveBeenCalledWith(DRAFT_CONTRACT_ASK)
  })

  it('vet empty directions shows 提出候选方向 and auto-asks once', () => {
    const onAsk = renderPanel(base({ stage: 'vet', gate: { ok: false, reason: '还没选定一个方向' } }))
    expect(screen.getByTestId('propose-directions')).toHaveTextContent('提出候选方向')
    expect(onAsk).toHaveBeenCalledWith(PROPOSE_DIRECTIONS_ASK)
  })

  it('contract with RQ but no tasks shows 拆成研究任务 and auto-asks once', () => {
    const onAsk = renderPanel(base({
      stage: 'contract',
      gate: { ok: false, reason: '已是最后一步：确认契约并派生任务' },
      contract: {
        research_question: '小模型 RAG 能否追上大模型？',
        scope: [], inclusion_criteria: [], exclusion_criteria: [], success_criteria: [],
        assumptions: [], unknowns: [], must_cover: [],
      },
    }))
    expect(screen.getByTestId('propose-tasks')).toHaveTextContent('拆成研究任务')
    expect(onAsk).toHaveBeenCalledWith(PROPOSE_TASKS_ASK)
  })

  it('intake empty has no stage kickoff auto-ask (chat starters own that)', () => {
    const onAsk = renderPanel(base({ stage: 'intake' }))
    expect(screen.queryByTestId('scan-landscape')).not.toBeInTheDocument()
    expect(screen.queryByTestId('draft-contract')).not.toBeInTheDocument()
    expect(onAsk).not.toHaveBeenCalled()
  })

  it('shows guided offer soft-gate and declines stay in 开题 chat', async () => {
    const view = base({
      stage: 'landscape',
      guided_offer: {
        status: 'pending',
        topic: '注意力',
        reason: '用户连 attention 是什么都不清楚',
        prompt_zh: '检测到基础缺口「注意力」，是否进入引导学习？',
      },
    })
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/guided-offer')) {
        const body = JSON.parse(String(init?.body ?? '{}')) as { decision: string }
        expect(body.decision).toBe('decline')
        return new Response(JSON.stringify({ ...view, guided_offer: { ...view.guided_offer!, status: 'declined' } }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }
      return new Response(JSON.stringify(view), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    vi.stubGlobal('fetch', fetchMock)
    renderPanel(view)
    expect(screen.getByTestId('guided-offer-card')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '先留在开题对话' }))
    await waitFor(() => expect(fetchMock.mock.calls.some((c) => String(c[0]).includes('/guided-offer'))).toBe(true))
  })
})
