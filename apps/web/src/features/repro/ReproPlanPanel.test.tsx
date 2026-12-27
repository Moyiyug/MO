import { fireEvent, render as renderUi, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { Link, MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'

import { MOError } from '@/api/client'
import type { ReproRun } from '@/api/repro'

const approve = vi.fn()
const execute = vi.fn()
const revise = vi.fn()
const recover = vi.fn()
let approvalError: MOError | undefined
vi.mock('@/api/repro', () => ({
  useApproveReproPlan: () => ({ mutate: approve, isPending: false, error: approvalError }),
  useExecuteRepro: () => ({ mutate: execute, isPending: false }),
  useReviseReproEnvironment: () => ({ mutate: revise, isPending: false }),
  useRecoverRepro: () => ({ mutate: recover, isPending: false }),
}))

import { ReproPlanPanel } from './ReproPlanPanel'
import { useReproHistoryHref } from './reproHistoryNavigation'
vi.mock('./ReproDesignEditor', () => ({ ReproDesignEditor: () => <p>设计字段编辑器</p> }))

const run = {
  id: 'r1', status: 'awaiting_approval', mode: 'reproduce',
  plan: { version: 1, hash: 'reviewed-hash', target: null, authorization: {}, blockers: [] },
} as unknown as ReproRun

const render = (ui: ReactNode) => renderUi(ui, { wrapper: MemoryRouter })

function RelatedAttemptReturn() {
  const location = useLocation()
  const href = useReproHistoryHref()
  return <><output data-testid="related-location">{location.pathname}{location.search}</output><Link to={href}>返回历史</Link></>
}

it.each([
  ['查看上一尝试', 'prior'], ['查看恢复尝试', 'recovery'], ['查看设计修订尝试', 'design'],
])('preserves the exact history context through %s and its return', (label, id) => {
  const history = '/repro?view=history&q=sample&status=blocked&cursor=older'
  renderUi(<MemoryRouter initialEntries={[{ pathname: '/repro/current', state: { reproHistoryHref: history } }]}>
    <ReproPlanPanel run={{ ...run, plan: { ...run.plan!, previous_run_id: 'prior' }, recovery_candidate_id: 'recovery', revision_candidate_id: 'design' }} />
    <RelatedAttemptReturn />
  </MemoryRouter>)
  fireEvent.click(screen.getByRole('link', { name: label }))
  expect(screen.getByTestId('related-location')).toHaveTextContent(`/repro/${id}`)
  expect(screen.getByRole('link', { name: '返回历史' })).toHaveAttribute('href', history)
  fireEvent.click(screen.getByRole('link', { name: '返回历史' }))
  expect(screen.getByTestId('related-location')).toHaveTextContent(history)
})

beforeEach(() => { approve.mockClear(); execute.mockClear(); revise.mockClear(); approvalError = undefined })

it('groups review details and folds the approved plan without hiding execution', () => {
  const view = render(<ReproPlanPanel run={run} />)
  for (const name of ['目标', '环境', '授权', '限制']) expect(screen.getByRole('heading', { name })).toBeTruthy()
  view.rerender(<ReproPlanPanel run={{ ...run, status: 'approved' }} />)
  const disclosure = screen.getByText('已批准计划 · 第 1 版').closest('details')
  expect(disclosure).not.toHaveAttribute('open')
  expect(screen.getByRole('button', { name: '开始执行' })).toBeVisible()
})

it('shows repository candidates and unknown conditions when the plan has no fixed target', () => {
  const repository = {
    readme_commands: ['python demo.py --data samples.csv'],
    entrypoints: ['demo.py'],
    open_questions: ['请确认运行所需数据集及其来源。'],
  }
  render(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!, repository } }} />)
  expect(screen.getByText('README 候选命令')).toBeVisible()
  expect(screen.getByText('python demo.py --data samples.csv')).toBeVisible()
  expect(screen.getByText('候选入口文件')).toBeVisible()
  expect(screen.getByText('demo.py')).toBeVisible()
  expect(screen.getByText('请确认运行所需数据集及其来源。')).toBeVisible()
  expect(screen.getByText(/尚未运行/)).toBeVisible()
  expect(approve).not.toHaveBeenCalled()
  expect(execute).not.toHaveBeenCalled()
})

it('shows the exact command, inputs and passing condition before confirming a proposed minimum validation', () => {
  render(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!,
    minimum_validation: { status: 'proposed', inputs: ['使用仓库中的 tiny.txt，无需外部数据'], expected_output: ['result=42', 'complete'] },
    target: { kind: 'readme_example', description: '验证 CPU 示例', argv: ['python', 'check.py'],
      cwd: 'examples', source_ref: 'README.md:12', source_files: ['README.md', 'examples/check.py'],
      expected_exit_code: 0, stdout_regex: 'result=42' },
  } }} />)
  expect(screen.getByRole('heading', { name: 'MO 提议的最小验证' })).toBeVisible()
  expect(screen.getByText('运行命令')).toBeVisible()
  expect(screen.getByText('python check.py')).toBeVisible()
  expect(screen.getByText('使用仓库中的 tiny.txt，无需外部数据')).toBeVisible()
  expect(screen.getByText('通过条件')).toBeVisible()
  expect(screen.getByText('result=42')).toBeVisible()
  expect(screen.getByText('result=42 complete')).toBeVisible()
  expect(screen.getByText('README.md:12')).toBeVisible()
  expect(screen.getByText('examples/check.py')).toBeVisible()
  expect(screen.getByText(/尚未运行/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '批准此计划' }))
  expect(approve).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 1, plan_hash: 'reviewed-hash' } })
  expect(execute).not.toHaveBeenCalled()
})

it('explains missing evidence before a proposed minimum validation can be reviewed', () => {
  render(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!,
    minimum_validation: { status: 'needs_input', inputs: ['样本文件'], reason: 'README 中缺少可核对的预期输出。' },
  } }} />)
  expect(screen.getByRole('heading', { name: '最小验证方案待补充' })).toBeVisible()
  expect(screen.getByText('README 中缺少可核对的预期输出。')).toBeVisible()
  expect(screen.getByText('样本文件')).toBeVisible()
  expect(screen.getByRole('button', { name: '批准此计划' })).toBeDisabled()
})

it.each(['pytest', 'unittest'] as const)('explains %s acceptance before approval without requiring an output regex', (framework) => {
  render(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!,
    minimum_validation: { status: 'proposed', inputs: [], warnings: ['源码布局需要先批准安装项目。'] },
    target: { kind: 'test_suite', description: '运行仓库测试', argv: ['python', '-m', framework],
      source_ref: 'tests/test_example.py', source_files: ['tests/test_example.py'], test_framework: framework },
  } }} />)
  expect(screen.getByText(/至少一项测试实际通过/)).toBeVisible()
  expect(screen.getByText(/全部跳过或未发现测试不算通过/)).toBeVisible()
  expect(screen.getByText(/最终测试摘要/)).toBeVisible()
  expect(screen.getByText('源码布局需要先批准安装项目。')).toBeVisible()
  expect(screen.queryByText('输出检查：')).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: '批准此计划' })).toBeEnabled()
  expect(execute).not.toHaveBeenCalled()
})

it('shows the Python snippet as readable code for an inline minimum validation command', () => {
  const snippet = 'from engine import Value\nprint(Value(42).data)'
  render(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!,
    minimum_validation: { status: 'proposed', inputs: [] },
    target: { kind: 'readme_example', description: '运行文档示例', argv: ['python', '-B', '-c', snippet],
      source_ref: 'README.md:12', source_files: ['README.md', 'engine.py'], stdout_regex: '42' },
  } }} />)
  expect(screen.getByText('python -B -c')).toBeVisible()
  const code = screen.getByText(snippet, { normalizer: (value) => value })
  expect(code.parentElement).toHaveProperty('tagName', 'PRE')
  expect(code).toBeVisible()
  expect(screen.getByText('查看完整命令参数')).toBeVisible()
})

it('keeps blockers before approval and shows the explicit environment capability', () => {
  render(<ReproPlanPanel run={{ ...run, allowed_actions: ['revise_environment'], plan: { ...run.plan!, blockers: ['缺少兼容环境'] } }} />)
  expect(screen.getByText('缺少兼容环境')).toBeVisible()
  expect(screen.queryByText(/此计划当前没有可用的环境修订/)).toBeNull()
  expect(screen.getByRole('button', { name: '使用工作区环境生成新版计划' })).toBeVisible()
  expect(screen.queryByRole('button', { name: '批准此计划' })).toBeNull()
})

it('shows a blocked design separately from command verification', () => {
  render(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!, experiment_review: {
    schema_version: 1, design_hash: 'design', source_binding: 'source', status: 'blocked',
    checked_fields: [], unconfirmed_fields: [],
    issues: [{ code: 'SAMPLE_CAPACITY_EXCEEDED', field: 'planned_base_sizes', severity: 'block', message: '底库最多 1597 条' }],
  } } }} />)
  expect(screen.getByText('条件冲突')).toBeTruthy()
  expect(screen.getByText('底库最多 1597 条')).toBeTruthy()
  expect(screen.getByText(/当前详情无法直接修改实验设计/)).toBeTruthy()
  expect(screen.getByText('目标验证')).toBeTruthy()
  expect((screen.getByRole('button', { name: '批准此计划' }) as HTMLButtonElement).disabled).toBe(true)
})

it('loads the current plan after a version conflict and binds the next approval to it', async () => {
  approvalError = new MOError(409, 'PLAN_CHANGED', 'private details')
  const onRefresh = vi.fn().mockResolvedValue(undefined)
  const view = render(<ReproPlanPanel run={run} onRefresh={onRefresh} />)
  const button = screen.getByRole('button', { name: '批准此计划' })
  expect(button).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: '载入当前计划' }))
  expect(await screen.findByText(/已载入服务端计划/)).toHaveAttribute('role', 'status')
  expect(onRefresh).toHaveBeenCalledOnce()
  view.rerender(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!, version: 2, hash: 'new-hash' } }} onRefresh={onRefresh} />)
  fireEvent.click(button)
  expect(approve).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 2, plan_hash: 'new-hash' } })
  expect(execute).not.toHaveBeenCalled()
})

it('binds approval to the displayed plan without starting execution', () => {
  render(<ReproPlanPanel run={run} />)
  fireEvent.click(screen.getByRole('button', { name: '批准此计划' }))
  expect(approve).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 1, plan_hash: 'reviewed-hash' } })
  expect(execute).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: '开始执行' })).toBeNull()
})

it('describes the plan-bound command and keeps installation and execution explicit', () => {
  render(<ReproPlanPanel run={{ ...run, plan: { ...run.plan!, authorization: {
    approval_mode: 'reviewed_plan', approved_command: { argv: ['python', 'check.py'], cwd: '.' },
  } } }} />)
  expect(screen.getByText(/只涵盖计划中这条固定验证命令/)).toBeVisible()
  expect(screen.getByText(/额外命令、依赖安装和资源下载.*单独/)).toBeVisible()
  expect(screen.queryByRole('button', { name: '开始执行' })).not.toBeInTheDocument()
})

it('offers explicit execution only after server approval', () => {
  render(<ReproPlanPanel run={{ ...run, status: 'approved' }} />)
  fireEvent.click(screen.getByRole('button', { name: '开始执行' }))
  expect(execute).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 1, plan_hash: 'reviewed-hash' } })
  expect(approve).not.toHaveBeenCalled()
})

it('uses the explicit server action subset and exposes a real design editor', () => {
  render(<ReproPlanPanel run={{ ...run, allowed_actions: ['revise_design'] }} />)
  expect(screen.queryByRole('button', { name: '批准此计划' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '修订实验条件' }))
  expect(screen.getByText('设计字段编辑器')).toBeTruthy()
})

it('ignores unknown action ids without granting legacy approvals', () => {
  render(<ReproPlanPanel run={{ ...run, allowed_actions: ['future_action' as never] }} />)
  expect(screen.queryByRole('button', { name: '批准此计划' })).toBeNull()
  expect(screen.queryByRole('button', { name: '修订实验条件' })).toBeNull()
})

it('keeps historical and blocked plans read only', () => {
  render(<ReproPlanPanel run={{ ...run, readonly: true, status: 'interrupted' }} />)
  expect(screen.queryByRole('button')).toBeNull()
  expect(screen.getByText(/运行已中断/)).toBeTruthy()
})

it('shows the directory, expected exit and environment before approval', () => {
  render(<ReproPlanPanel run={{ ...run, plan: {
    ...run.plan!, environment: { python: { executable: 'python', version: '3.13' } },
    repository: { readme_commands: ['python demo.py'] },
    target: { kind: 'test_suite', description: 'negative test', argv: ['python', 'check.py'], cwd: 'tests',
      source_ref: 'README.md', source_files: ['README.md'], expected_exit_code: 3, stdout_regex: 'expected' },
  } }} />)
  expect(screen.getByText(/工作目录：tests · 预期退出码：3/)).toBeTruthy()
  expect(screen.getByText(/Python 3.13/)).toBeTruthy()
  expect(screen.queryByText('README 候选命令')).not.toBeInTheDocument()
})

it('requests a reviewed environment revision without approving or executing it', () => {
  const onRevised = vi.fn()
  render(<ReproPlanPanel run={{ ...run, status: 'needs_user', can_revise_environment: true }} onRevised={onRevised} />)
  fireEvent.click(screen.getByRole('button', { name: '使用工作区环境生成新版计划' }))
  expect(revise).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 1, plan_hash: 'reviewed-hash' } }, { onSuccess: onRevised })
  expect(approve).not.toHaveBeenCalled()
  expect(execute).not.toHaveBeenCalled()
})
