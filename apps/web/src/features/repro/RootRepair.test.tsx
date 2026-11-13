import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/renderWithProviders'
import { RootRepair } from './RootRepair'

const calls: Record<string, unknown>[] = []
let reply: (input: Record<string, unknown>) => Response | Promise<Response>
let configReads = 0
let failConfig = false
const plan = ['icacls "D:\\ws" /save "b.acl"', 'icacls "D:\\ws" /grant "*S-1:(OI)(CI)F"']
beforeEach(() => {
  calls.length = 0; configReads = 0; failConfig = false
  reply = (input) => Response.json(input.dry_run ? { plan } : { ok: true })
  vi.stubGlobal('fetch', vi.fn(async (_url, options) => {
    if (options?.method === 'POST') {
      const input = JSON.parse(String(options.body)); calls.push(input); return reply(input)
    }
    configReads++
    return failConfig ? Response.json({ detail: 'C:/secret/token' }, { status: 503 })
      : Response.json({ workspace_root_configured: true, workspace_root: { configured: 'D:\\ws', effective: 'other', fallback: true }, items: [] })
  }))
})
afterEach(() => vi.unstubAllGlobals())
function Harness() {
  const [show, setShow] = useState(true)
  return <><button onClick={() => setShow(!show)}>切换视图</button>{show ? <RootRepair path={'D:\\ws'} /> : <p>历史</p>}</>
}
async function start() {
  fireEvent.click(screen.getByTestId('repro-root-repair'))
  fireEvent.click(await screen.findByTestId('repro-root-repair-go'))
}
function toggle() { fireEvent.click(screen.getByRole('button', { name: '切换视图' })) }

it('shows exact repair commands and only confirms explicitly', async () => {
  renderWithProviders(<Harness />)
  fireEvent.click(screen.getByTestId('repro-root-repair'))
  await waitFor(() => expect(calls).toEqual([{ path: 'D:\\ws', dry_run: true }]))
  expect(await screen.findByTestId('repro-root-repair-confirm')).toHaveTextContent('/grant')
  expect(screen.getByTestId('repro-root-repair-confirm')).toHaveTextContent('失败时尝试回滚')
  fireEvent.click(screen.getByTestId('repro-root-repair-go'))
  await waitFor(() => expect(calls[1]).toEqual({ path: 'D:\\ws', confirm: true }))
  expect(await screen.findByTestId('repro-root-repair-result')).toHaveTextContent('已修复')
})
it('retains pending confirmation across unmount and consumes late response', async () => {
  let release!: (value: Response) => void
  reply = (input) => input.dry_run ? Response.json({ plan }) : new Promise((resolve) => { release = resolve })
  renderWithProviders(<Harness />); await start()
  await waitFor(() => expect(release).toBeTypeOf('function'))
  toggle(); toggle()
  expect(await screen.findByText('正在修复原目录权限。')).toBeInTheDocument()
  expect(screen.queryByTestId('repro-root-repair')).not.toBeInTheDocument()
  await act(async () => { release(Response.json({ ok: true })) })
  expect(await screen.findByTestId('repro-root-repair-result')).toHaveTextContent('已修复')
  expect(calls.filter((call) => call.confirm)).toHaveLength(1)
})
it('keeps unknown repair locked after navigation and a failed real config reread', async () => {
  reply = (input) => input.dry_run ? Response.json({ plan }) : Promise.reject(new TypeError('C:/secret/token'))
  renderWithProviders(<Harness />); await start()
  expect(await screen.findByTestId('repro-root-repair-result')).toHaveTextContent('暂时无法确认')
  toggle(); toggle()
  expect(await screen.findByTestId('repro-root-repair-result')).toHaveTextContent('暂时无法确认')
  await waitFor(() => expect(screen.getByRole('button', { name: '重新读取工作区配置' })).toBeEnabled())
  const before = configReads; failConfig = true
  fireEvent.click(screen.getByRole('button', { name: '重新读取工作区配置' }))
  expect(await screen.findByText('工作区配置读取失败，仍不能确认上次修复结果。')).toBeInTheDocument()
  expect(configReads).toBeGreaterThan(before)
  expect(screen.queryByTestId('repro-root-repair')).not.toBeInTheDocument()
  expect(screen.queryByText(/secret\/token/)).not.toBeInTheDocument()
  failConfig = false
  fireEvent.click(screen.getByRole('button', { name: '重新读取工作区配置' }))
  expect(await screen.findByText('当前仍使用备用目录，无法确认上次修复结果；请联系服务管理员核对。')).toBeInTheDocument()
  expect(calls.filter((call) => call.confirm)).toHaveLength(1)
})
it.each([
  [{ ok: false }, '未修改目录权限'],
  [{ ok: false, backup: 'C:/secret/backup', rolled_back: true }, '已回滚目录权限'],
  [{ ok: false, backup: 'C:/secret/backup', rolled_back: false }, '目录权限可能仍有改动'],
])('reports truthful safe repair outcomes %j', async (result, expected) => {
  reply = (input) => Response.json(input.dry_run ? { plan } : { ...result, message: 'C:/secret/token', steps: [] })
  renderWithProviders(<Harness />); await start()
  expect(await screen.findByTestId('repro-root-repair-result')).toHaveTextContent(expected)
  expect(screen.queryByText(/C:\/secret/)).not.toBeInTheDocument()
})
it.each([{}, { plan: [] }])('offers retry for unusable repair preview %j', async (response) => {
  reply = () => Response.json(response)
  renderWithProviders(<Harness />)
  fireEvent.click(screen.getByTestId('repro-root-repair'))
  expect(await screen.findByText('未取得可审阅的修复方案，请重新读取。')).toBeInTheDocument()
  expect(screen.queryByTestId('repro-root-repair-go')).not.toBeInTheDocument()
  expect(screen.getByTestId('repro-root-repair')).toBeEnabled()
})
