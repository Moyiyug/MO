import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { ReproRun } from '@/api/repro'
import { renderWithProviders } from '@/test/renderWithProviders'

import { ReproHome } from './ReproHome'
import { useReproPreparation } from './reproPreparation'
import { useReproHistoryHref, useReproHistoryPosition } from './reproHistoryNavigation'

const fetchMock = vi.fn<typeof fetch>()
const listRequests: URL[] = []
const writes: { path: string; input: Record<string, unknown> }[] = []
const deletedIds = new Set<string>()
const history = Array.from({ length: 60 }, (_, index) => ({
  id: `r${index + 1}`, project_id: `project-${index}`, title: index === 59 ? '最早的实验' : '同一仓库', repo_url: 'https://github.com/example/repo',
  attempt: index + 1, started: 1_700_000_000 - index, status: index < 3 ? 'running' : 'done',
  plan: { target: { description: '目标摘要' } }, verdict: 'blocked',
} as unknown as ReproRun))

let failHistory = false
let repairFallback: boolean | undefined
let workspaceNote: string | undefined
let previewReply: (input: Record<string, unknown>) => Response | Promise<Response>
let importReply: (input: Record<string, unknown>) => Response
let createReply: () => Response | Promise<Response>

function previewOf(input: Record<string, unknown>) {
  const name = input.path ?? input.repo_url
  return Response.json({
    preview_id: name, display_name: name, manifest_hash: `hash-${name}`,
    total_bytes: 42, entries: [{ path: 'README.md', type: 'file' }],
  })
}

beforeEach(() => {
  useReproPreparation.setState(useReproPreparation.getInitialState(), true)
  useReproHistoryPosition.setState(undefined, true)
  listRequests.length = 0
  writes.length = 0
  deletedIds.clear()
  failHistory = false
  repairFallback = undefined
  workspaceNote = undefined
  previewReply = previewOf
  importReply = () => Response.json({ source_id: 's1' })
  createReply = () => Response.json({ id: 'created' })
  fetchMock.mockReset()
  fetchMock.mockImplementation(async (url, request) => {
    const address = new URL(String(url), 'http://127.0.0.1:8000')
    if (request?.method === 'DELETE') {
      const id = address.pathname.split('/').at(-1)!
      deletedIds.add(id)
      return Response.json({ deleted_run_ids: [id] })
    }
    if (request?.method === 'POST') {
      const input = JSON.parse(String(request.body))
      writes.push({ path: address.pathname, input })
      if (address.pathname.endsWith('/workspace-root/repair')) {
        if (input.dry_run) return Response.json({ plan: ['backup', 'grant'] })
        repairFallback = false
        return Response.json({ ok: true })
      }
      if (address.pathname.endsWith('/preview')) return previewReply(input)
      if (address.pathname.endsWith('/import')) return importReply(input)
      return createReply()
    }
    listRequests.push(address)
    if (failHistory) return Response.json({ detail: 'C:/private/token' }, { status: 503 })
    const q = address.searchParams.get('q')
    const status = address.searchParams.get('status')
    const offset = Number(address.searchParams.get('cursor') ?? 0)
    const limit = Number(address.searchParams.get('limit') ?? 25)
    const items = history.filter((run) => !deletedIds.has(run.id) && (!q || run.title.includes(q)) && (!status || run.status === status))
    return Response.json({
      workspace_root_configured: true,
      ...(repairFallback === undefined ? {} : { workspace_root: { configured: 'D:/workspace', effective: repairFallback ? 'D:/fallback' : 'D:/workspace', fallback: repairFallback, note: workspaceNote } }),
      items: items.slice(offset, offset + limit),
      next_cursor: offset + limit < items.length ? String(offset + limit) : null,
    })
  })
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => vi.unstubAllGlobals())

function renderHome(entry = '/repro') {
  return renderWithProviders(
    <MemoryRouter initialEntries={[entry]}>
      <main id="main-content">
        <Routes>
          <Route path="/repro" element={<ReproHome />} />
          <Route path="/repro/:runId" element={<HistoryReturn />} />
        </Routes>
      </main>
    </MemoryRouter>,
  )
}

function HistoryReturn() {
  const href = useReproHistoryHref()
  return <Link to={href}>返回</Link>
}

function click(name: string) {
  fireEvent.click(screen.getByRole('button', { name }))
}

async function confirmSource(input = 'https://github.com/example/repo') {
  fireEvent.change(screen.getByLabelText('仓库地址'), { target: { value: input } })
  click('预览来源')
  fireEvent.click(await screen.findByRole('button', { name: '确认此来源' }))
}

it('requires explicit confirmation and imports only the matching host-directory preview', async () => {
  renderHome()
  fireEvent.click(screen.getByRole('radio', { name: '本机目录' }))
  fireEvent.change(screen.getByLabelText('服务主机上的目录'), { target: { value: 'D:/实验 仓库' } })
  expect(writes).toHaveLength(0)
  click('预览来源')
  const confirmation = await screen.findByRole('button', { name: '确认此来源' })
  expect(screen.queryByTestId('repro-start')).not.toBeInTheDocument()
  expect(writes).toEqual([{ path: '/repro/sources/preview', input: { path: 'D:/实验 仓库' } }])
  fireEvent.click(confirmation)
  click('导入并生成计划')
  await waitFor(() => expect(writes).toHaveLength(3))
  expect(writes[1]).toEqual({ path: '/repro/sources/import', input: { preview_id: 'D:/实验 仓库', manifest_hash: 'hash-D:/实验 仓库' } })
  expect(writes[2]).toMatchObject({ path: '/repro/runs', input: { source_id: 's1', mode: 'reproduce' } })
  expect(writes[2].input).toHaveProperty('propose_minimum', true)
  expect(writes[2].input).not.toHaveProperty('repo_url')
})

it.each([false, true])('limits approval of a fixed command to verification mode (diagnose: %s)', async (diagnose) => {
  renderHome()
  await confirmSource()
  expect(screen.queryByRole('radiogroup', { name: '命令审批方式' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByText('明确验收标准（可选）'))
  fireEvent.click(screen.getByLabelText('固定本次命令与预期输出'))
  const approvalGroup = screen.getByRole('radiogroup', { name: '命令审批方式' })
  const options = within(approvalGroup)
  const reviewedPlan = options.getByRole('radio', { name: '随计划批准固定命令' })
  expect(approvalGroup).toHaveAccessibleDescription(/固定命令可随计划一次性批准/)
  expect(options.getByRole('radio', { name: '逐项确认' })).toBeChecked()
  expect(reviewedPlan).toBeEnabled()
  fireEvent.change(screen.getByLabelText('目标说明'), { target: { value: '复核样本数量' } })
  fireEvent.change(screen.getByLabelText(/^命令参数/), { target: { value: 'python\nexample.py' } })
  fireEvent.change(screen.getByLabelText(/^依据与脚本文件/), { target: { value: 'README.md\nexample.py' } })
  fireEvent.change(screen.getByLabelText('必须出现的输出（正则表达式）'), { target: { value: 'sample_count=4' } })
  fireEvent.click(reviewedPlan)
  expect(reviewedPlan).toBeChecked()
  if (diagnose) {
    fireEvent.click(screen.getByRole('radio', { name: '只诊断不运行' }))
    expect(approvalGroup).not.toBeInTheDocument()
  }
  click('导入并生成计划')
  await waitFor(() => expect(writes).toHaveLength(3))
  if (diagnose) expect(writes[2].input).not.toHaveProperty('approval_mode')
  else expect(writes[2].input).toHaveProperty('approval_mode', 'reviewed_plan')
})

it('explains how to proceed when fixed acceptance details are unknown', async () => {
  renderHome()
  await confirmSource()
  fireEvent.click(screen.getByText('明确验收标准（可选）'))
  const fixedTarget = screen.getByRole('checkbox', { name: '固定本次命令与预期输出' })
  fireEvent.click(fixedTarget)
  expect(screen.getByLabelText(/^命令参数/)).toHaveValue('')
  expect(screen.getByLabelText(/^依据与脚本文件/)).toHaveValue('')
  click('导入并生成计划')
  expect(screen.getByRole('alert')).toHaveTextContent('请填写目标说明、命令参数、依据文件和预期输出，或取消固定验收后先生成计划。')
  expect(writes).toHaveLength(1)

  fireEvent.click(fixedTarget)
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  click('导入并生成计划')
  await waitFor(() => expect(writes).toHaveLength(3))
  expect(writes[2].input).toHaveProperty('propose_minimum', true)
  expect(writes[2].input).not.toHaveProperty('verification_target')
})

it('shows the public preview failure reason and leaves the source available for retry', async () => {
  previewReply = () => Response.json({
    error: 'URL_BLOCKED', detail: 'HTTPS 仓库必须解析到公网地址。',
  }, { status: 400 })
  renderHome()
  click('karpathy/micrograd')
  click('预览来源')
  expect(await screen.findByText('HTTPS 仓库必须解析到公网地址。')).toBeInTheDocument()
  expect(screen.getByLabelText('仓库地址')).toHaveValue('https://github.com/karpathy/micrograd')
  expect(screen.getByRole('button', { name: '预览来源' })).toBeEnabled()
  expect(writes).toHaveLength(1)
})

it('discards a late preview even when the source text changes back', async () => {
  let release!: (response: Response) => void
  previewReply = () => new Promise((resolve) => { release = resolve })
  renderHome()
  const field = screen.getByLabelText('仓库地址')
  const first = 'https://github.com/example/first'
  fireEvent.change(field, { target: { value: first } })
  click('预览来源')
  await waitFor(() => expect(release).toBeTypeOf('function'))
  expect(field).toBeEnabled()
  fireEvent.change(field, { target: { value: 'https://github.com/example/other' } })
  fireEvent.change(field, { target: { value: first } })
  await act(async () => { release(previewOf({ repo_url: first })) })
  expect(screen.queryByRole('button', { name: '确认此来源' })).not.toBeInTheDocument()
  expect(screen.queryByTestId('repro-start')).not.toBeInTheDocument()
  previewReply = previewOf
  click('预览来源')
  expect(await screen.findByRole('button', { name: '确认此来源' })).toBeEnabled()
})

it('requires a fresh preview and preserves goals when import rejects an expired manifest', async () => {
  importReply = () => Response.json({ error: 'SOURCE_PREVIEW_INVALID', detail: 'C:/private/token' }, { status: 409 })
  renderHome()
  await confirmSource()
  fireEvent.change(screen.getByLabelText('本次目标（可选）'), { target: { value: '保持这个目标' } })
  click('导入并生成计划')
  expect(await screen.findByText(/预览已过期/)).toBeInTheDocument()
  expect(screen.queryByText(/private\/token/)).not.toBeInTheDocument()
  expect(screen.queryByTestId('repro-start')).not.toBeInTheDocument()
  await confirmSource()
  expect(screen.getByLabelText('本次目标（可选）')).toHaveValue('保持这个目标')
  expect(writes.map(({ path }) => path)).toEqual(['/repro/sources/preview', '/repro/sources/import', '/repro/sources/preview'])
})

it('retains inputs and uses the same imported snapshot for a corrected explicit retry after a known failure', async () => {
  createReply = () => Response.json({ error: 'BAD_VERIFICATION_TARGET', detail: 'C:/private/token' }, { status: 400 })
  renderHome()
  await confirmSource()
  const notes = screen.getByLabelText('本次目标（可选）')
  fireEvent.change(notes, { target: { value: '初次目标' } })
  click('导入并生成计划')
  expect(await screen.findByRole('alert')).toHaveTextContent('或取消固定验收后重新生成计划')
  expect(screen.queryByText(/private\/token/)).not.toBeInTheDocument()
  expect(notes).toHaveValue('初次目标')
  fireEvent.change(notes, { target: { value: '修正目标' } })
  createReply = () => Response.json({ id: 'created' })
  click('生成待审阅计划')
  await waitFor(() => expect(writes).toHaveLength(4))
  expect(writes[3].input).toMatchObject({ source_id: 's1', notes: '修正目标' })
})

it.each(['transport', '503'])('keeps unknown creation locked until a successful history read and a separate opt-in (%s)', async (failure) => {
  createReply = () => failure === 'transport'
    ? Promise.reject(new TypeError('transport broke'))
    : Response.json({ detail: 'C:/private/token' }, { status: 503 })
  renderHome()
  await confirmSource()
  fireEvent.change(screen.getByLabelText('本次目标（可选）'), { target: { value: '待核对的目标' } })
  click('导入并生成计划')
  const check = await screen.findByRole('button', { name: '核对历史记录' })
  expect(screen.getByTestId('repro-start')).toBeDisabled()
  failHistory = true
  fireEvent.click(check)
  expect(await screen.findByRole('alert')).toHaveTextContent('读取失败')
  expect(screen.queryByRole('button', { name: '返回草稿并允许新建' })).not.toBeInTheDocument()
  failHistory = false
  click('重试')
  fireEvent.click(await screen.findByRole('button', { name: '返回草稿并允许新建' }))
  expect(screen.getByLabelText('本次目标（可选）')).toHaveValue('待核对的目标')
  expect(writes.filter(({ path }) => path === '/repro/runs')).toHaveLength(1)
})

it('keeps edits made while a submitted draft was awaiting a response', async () => {
  let release!: (response: Response) => void
  createReply = () => new Promise((resolve) => { release = resolve })
  renderHome()
  await confirmSource()
  const notes = screen.getByLabelText('本次目标（可选）')
  fireEvent.change(notes, { target: { value: '已提交的目标' } })
  click('导入并生成计划')
  await waitFor(() => expect(release).toBeTypeOf('function'))
  fireEvent.change(notes, { target: { value: '提交期间编辑的新目标' } })
  await act(async () => { release(Response.json({ id: 'created' })) })
  expect(await screen.findByRole('link', { name: '查看已生成的计划' })).toHaveAttribute('href', '/repro/created')
  expect(notes).toHaveValue('提交期间编辑的新目标')
  expect(writes.at(-1)?.input).toMatchObject({ notes: '已提交的目标' })
})

it('blocks candidate-confirmation Enter before it can submit the preparation form', async () => {
  renderHome()
  await confirmSource()
  fireEvent.click(screen.getByText('明确验收标准（可选）'))
  fireEvent.click(screen.getByLabelText('固定本次命令与预期输出'))
  const description = screen.getByLabelText('目标说明')
  fireEvent.compositionStart(description)
  expect(fireEvent.keyDown(description, { key: 'Enter', keyCode: 229, isComposing: true })).toBe(false)
  fireEvent.compositionEnd(description)
  expect(fireEvent.keyDown(description, { key: 'Enter', keyCode: 229 })).toBe(false)
  expect(writes).toHaveLength(1)
})

it('searches the full collection on the first page when the query or status changes', async () => {
  renderHome('/repro?view=history')
  const region = screen.getByRole('region', { name: '历史记录' })
  expect(await within(region).findAllByTestId('repro-run-link')).toHaveLength(25)
  click('下一页')
  await screen.findByText('第 26 次尝试')
  expect(listRequests.at(-1)?.searchParams.get('cursor')).toBe('25')
  const search = screen.getByRole('textbox', { name: '搜索复现历史' })
  fireEvent.change(search, { target: { value: '最早的实验' } })
  click('搜索')
  expect(await screen.findByText('最早的实验')).toBeInTheDocument()
  expect(listRequests.at(-1)?.searchParams.get('q')).toBe('最早的实验')
  expect(listRequests.at(-1)?.searchParams.has('cursor')).toBe(false)
  fireEvent.change(screen.getByRole('combobox', { name: '运行状态' }), { target: { value: 'running' } })
  expect(await screen.findByText('无匹配结果')).toBeInTheDocument()
  expect(listRequests.at(-1)?.searchParams.get('status')).toBe('running')
  fireEvent.change(screen.getByRole('textbox', { name: '搜索复现历史' }), { target: { value: '' } })
  click('搜索')
  expect(await screen.findAllByTestId('repro-run-link')).toHaveLength(3)
  expect(screen.getByText('第 3 次尝试')).toBeInTheDocument()
  expect(screen.getAllByText('目标摘要')).toHaveLength(3)
  expect(screen.getAllByText('验收受阻')).toHaveLength(3)
})

it('restores the selected row and scroll on return to a paged history', async () => {
  renderHome('/repro?view=history')
  await screen.findAllByTestId('repro-run-link')
  click('下一页')
  const row = await screen.findByText('第 45 次尝试')
  const main = document.querySelector('main')!
  main.scrollTop = 530
  fireEvent.click(row.closest('a')!)
  const back = await screen.findByRole('link', { name: '返回' })
  main.scrollTop = 0
  fireEvent.click(back)
  const restored = await screen.findByText('第 45 次尝试')
  expect(restored.closest('a')).toHaveFocus()
  expect(main.scrollTop).toBe(530)
})

it('confirms deletion of inactive reproduction history', async () => {
  renderHome('/repro?view=history&q=最早的实验')
  expect(await screen.findByText('最早的实验')).toBeInTheDocument()
  click('删除复现历史：最早的实验')
  const dialog = screen.getByRole('dialog', { name: '删除复现历史？' })
  expect(dialog).toHaveTextContent('全部尝试')
  expect(deletedIds.size).toBe(0)
  fireEvent.click(within(dialog).getByRole('button', { name: '确认删除' }))
  await waitFor(() => expect(screen.queryByText('最早的实验', { selector: 'strong' })).not.toBeInTheDocument())
  expect(deletedIds).toEqual(new Set(['r60']))
})

it('shows one reachable preparation step and preserves the goal across source changes', async () => {
  renderHome()
  expect(screen.getByRole('button', { name: '选择来源' })).toHaveAttribute('aria-current', 'step')
  expect(screen.getByRole('button', { name: '确认文件' })).toBeDisabled()
  expect(screen.queryByLabelText('本次目标（可选）')).not.toBeInTheDocument()
  await confirmSource()
  expect(screen.getByRole('button', { name: '目标与限制' })).toHaveAttribute('aria-current', 'step')
  fireEvent.change(screen.getByLabelText('本次目标（可选）'), { target: { value: '保留目标' } })
  click('返回确认文件')
  expect(screen.getByRole('button', { name: '确认文件' })).toHaveAttribute('aria-current', 'step')
  click('修改来源')
  fireEvent.change(screen.getByLabelText('仓库地址'), { target: { value: 'https://github.com/example/new' } })
  expect(screen.getByRole('button', { name: '目标与限制' })).toBeDisabled()
  await confirmSource('https://github.com/example/new')
  expect(screen.getByLabelText('本次目标（可选）')).toHaveValue('保留目标')
})

it('retains a late accepted plan link when creation completes away from the form', async () => {
  let release!: (response: Response) => void
  createReply = () => new Promise((resolve) => { release = resolve })
  renderHome()
  await confirmSource()
  click('导入并生成计划')
  await waitFor(() => expect(release).toBeTypeOf('function'))
  fireEvent.click(screen.getByRole('link', { name: '历史记录' }))
  await act(async () => { release(Response.json({ id: 'late-created' })) })
  expect(screen.getByRole('region', { name: '历史记录' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('link', { name: '新建复现' }))
  expect(await screen.findByRole('link', { name: '查看已生成的计划' })).toHaveAttribute('href', '/repro/late-created')
  expect(writes.filter(({ path }) => path === '/repro/runs')).toHaveLength(1)
})

it('keeps the overall verdict separate from a passing fixed target', async () => {
  const original = { ...history[0] }
  Object.assign(history[0], { verdict: 'partially_reproduced', verification: { target_verified: true, kind: 'test_suite' } })
  try {
    renderHome('/repro?view=history')
    const rows = await screen.findAllByTestId('repro-run-link')
    expect(rows[0]).toHaveTextContent('部分验证')
    expect(rows[0]).toHaveTextContent('目标测试已验证')
  } finally { history[0] = original }
})

it('keeps a usable fallback quiet and retains the repair receipt under workspace settings', async () => {
  repairFallback = true
  renderHome()
  const settings = await screen.findByText('工作区设置', { selector: 'summary' })
  expect(settings.closest('details')).not.toHaveAttribute('open')
  expect(writes).toHaveLength(0)
  click('karpathy/micrograd')
  expect(screen.getByRole('button', { name: '预览来源' })).toBeEnabled()
  fireEvent.click(settings)
  fireEvent.click(screen.getByTestId('repro-root-repair'))
  fireEvent.click(await screen.findByTestId('repro-root-repair-go'))
  expect(await screen.findByText('当前工作区已使用原目录。')).toBeInTheDocument()
  expect(screen.getByTestId('repro-root-repair-result')).toHaveTextContent('已修复')
  expect(screen.queryByTestId('repro-root-repair')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('link', { name: '历史记录' }))
  fireEvent.click(screen.getByRole('link', { name: '新建复现' }))
  expect((await screen.findByText('工作区设置', { selector: 'summary' })).closest('details')).not.toHaveAttribute('open')
  expect(await screen.findByTestId('repro-root-repair-result')).toHaveTextContent('已修复')
})

it('surfaces an unavailable workspace in the preparation flow', async () => {
  repairFallback = false
  workspaceNote = 'The configured directory and fallback could not be labeled.'
  renderHome()
  expect(await screen.findByText('工作区权限需要检查')).toBeVisible()
  expect(screen.queryByText('工作区设置', { selector: 'summary' })).not.toBeInTheDocument()
})

it('keeps unknown submission feedback reachable while inspecting an earlier step', async () => {
  createReply = () => Promise.reject(new TypeError('lost'))
  renderHome()
  await confirmSource()
  click('导入并生成计划')
  await screen.findByRole('button', { name: '核对历史记录' })
  click('选择来源')
  expect(screen.getByRole('button', { name: '核对历史记录' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '预览来源' })).toBeDisabled()
})

it('uses the summary edit controls to revisit reachable steps without losing the draft', async () => {
  renderHome()
  const summary = within(screen.getByRole('complementary', { name: '本次复现摘要' }))
  expect(summary.getByRole('button', { name: '编辑目标与模式' })).toBeDisabled()
  await confirmSource()
  fireEvent.change(screen.getByLabelText('本次目标（可选）'), { target: { value: '摘要跳转仍保留的目标' } })
  fireEvent.click(screen.getByRole('radio', { name: '只诊断不运行' }))
  fireEvent.click(summary.getByRole('button', { name: '编辑来源' }))
  expect(screen.getByLabelText('仓库地址')).toHaveValue('https://github.com/example/repo')
  fireEvent.click(summary.getByRole('button', { name: '编辑目标与模式' }))
  expect(screen.getByLabelText('本次目标（可选）')).toHaveValue('摘要跳转仍保留的目标')
  expect(screen.getByRole('radio', { name: '只诊断不运行' })).toBeChecked()
  expect(writes).toHaveLength(1)
})

it('keeps summary editing locked for an unknown creation result', async () => {
  createReply = () => Promise.reject(new TypeError('lost'))
  renderHome()
  await confirmSource()
  click('导入并生成计划')
  await screen.findByRole('button', { name: '核对历史记录' })
  const summary = within(screen.getByRole('complementary', { name: '本次复现摘要' }))
  expect(summary.getByRole('button', { name: '编辑来源' })).toBeDisabled()
  expect(summary.getByRole('button', { name: '编辑目标与模式' })).toBeDisabled()
  expect(writes.filter(({ path }) => path === '/repro/runs')).toHaveLength(1)
})

it('keeps descriptive source cards as native named radios without starting a preview', () => {
  renderHome()
  const group = screen.getByRole('radiogroup', { name: '来源类型' })
  const local = within(group).getByRole('radio', { name: '本机目录' })
  expect(local).toHaveAttribute('name', 'repro-source-kind')
  expect(local).toHaveAccessibleDescription('导入服务主机上的代码目录')
  fireEvent.click(local.closest('label')!)
  expect(local).toBeChecked()
  expect(screen.getByLabelText('服务主机上的目录')).toBeInTheDocument()
  expect(writes).toHaveLength(0)
})
